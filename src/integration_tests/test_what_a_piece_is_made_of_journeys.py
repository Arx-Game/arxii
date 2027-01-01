"""Journeys for what a piece is made of and set with (#6158).

Seren makes a gown. The recipe wants two bolts of any silk, and she holds plain silk and the
costly Umbra. She makes one gown without choosing, one from the Umbra she picks, and sews a
ruby into its hem. Worn, the fine gown is worth more prestige than the plain one.

The amounts here are worked out by hand from the rule in the issue: every 100 coppers of
material and gem worth is 1 prestige, as it already is for the garment's own worth, and a
card on fine materials adds its percent to that worth first.
"""

from __future__ import annotations

from decimal import Decimal

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_check_outcome
from world.distinctions.factories import DistinctionEffectFactory
from world.distinctions.services import delete_character_distinction, grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.items.constants import BodyRegion, EquipmentLayer, OwnershipEventType
from world.items.crafting.constants import CostConsumption, CraftingRecipeKind
from world.items.crafting.models import CraftingRecipe, ItemMaterial
from world.items.factories import (
    CraftingMaterialRequirementFactory,
    GemGradeFactory,
    GemInstanceDetailsFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    MaterialCategoryFactory,
    QualityTierFactory,
    TemplateSlotFactory,
    install_full_lab_station,
    wire_enchanting_crafting,
)
from world.items.gems.constants import GemAxis
from world.items.models import ItemInstance, ItemTemplate, OwnershipEvent
from world.items.trade.models import TradeItemStake, TradeSession
from world.mechanics.constants import FINE_MATERIALS_TARGET_NAME, GEAR_PERCENT_CATEGORY_NAME
from world.mechanics.test_helpers import grant_lever, lever_target
from world.societies.factories import LegendEntryFactory
from world.traits.factories import CharacterTraitValueFactory, CheckOutcomeFactory
from world.traits.models import Trait


class TheGownRemembersItsSilk(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.shop = self.make_room("Seren's Workroom")
        install_full_lab_station(RoomProfileFactory(objectdb=self.shop))
        wire_enchanting_crafting(base_difficulty_level=0)
        self.gown = ItemTemplate.objects.get(name="Craftable Dagger")
        self.gown.name = "Gown"
        self.gown.value = 0
        self.gown.adornment_capacity = 1
        self.gown.save()
        TemplateSlotFactory(
            template=self.gown,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        silks = MaterialCategoryFactory(name="Silks")
        recipe = CraftingRecipe.objects.get(
            kind=CraftingRecipeKind.ITEM_CREATE, output_item_template=self.gown
        )
        CraftingMaterialRequirementFactory(
            recipe=recipe, item_template=None, material_category=silks, quantity=2
        )
        self.seren = self.make_player("Seren", room=self.shop)
        self.stranger = self.make_player("Orrin", room=self.shop)
        self.watch(self.seren, self.stranger)
        self.sheet = self.seren.sheet_data
        CharacterTraitValueFactory(
            character=self.sheet, trait=Trait.objects.get(name="Enchanting"), value=50
        )
        self.ok = CheckOutcomeFactory(name="Ok", success_level=2)
        # The Umbra is made first, so "the plainest" can only come from the rule.
        self.umbra = self._carried(
            ItemTemplateFactory(
                name="Umbra", material_category=silks, material_grade=5, value=5000
            ),
            quantity=3,
        )
        self.plain = self._carried(
            ItemTemplateFactory(
                name="Plain Silk", material_category=silks, material_grade=1, value=100
            ),
            quantity=2,
        )
        self.ruby = self._carried(ItemTemplateFactory(name="Ruby", value=1000), quantity=1)
        GemInstanceDetailsFactory(
            item_instance=self.ruby,
            size_grade=GemGradeFactory(axis=GemAxis.SIZE, multiplier=Decimal("3.0")),
        )

    def _carried(self, template: ItemTemplate, *, quantity: int) -> ItemInstance:
        obj = ObjectDBFactory(db_key=template.name, db_typeclass_path="typeclasses.objects.Object")
        obj.db_location = self.seren
        obj.save(update_fields=["db_location"])
        item = ItemInstanceFactory(
            template=template,
            game_object=obj,
            holder_character_sheet=self.sheet,
            quantity=quantity,
        )
        self.seren.carried_items.invalidate()  # a factory put it in her hands
        return item

    def _make(self, name: str, using: str = "") -> ItemInstance:
        with force_check_outcome(self.ok):
            told = self.telnet(self.seren, f"craft create Gown name={name}{using}")
        self.assertIn(f"You craft {name}", told)
        return ItemInstance.objects.get(custom_name=name)

    def _made_of(self, item: ItemInstance) -> dict[str, int]:
        rows = ItemMaterial.objects.filter(item_instance=item).select_related("template")
        return {row.template.name: row.quantity for row in rows}

    def _row(self, item: ItemInstance) -> dict:
        page = self.api_as(self.seren).get(
            "/api/items/inventory/", {"character": self.seren.pk, "page_size": 100}
        )
        self.assertEqual(page.status_code, 200, page.content)
        return next(row for row in page.json()["results"] if row["id"] == item.pk)

    def _prestige_wearing(self, item: ItemInstance) -> int:
        self.telnet(self.seren, f"wear {item.custom_name}")
        persona = self.sheet.primary_persona
        persona.refresh_from_db()
        worn = persona.prestige_from_items
        self.telnet(self.seren, f"remove {item.custom_name}")
        return worn

    def test_the_plainest_cloth_is_used_unless_she_picks(self) -> None:
        self.assertEqual(self._made_of(self._make("Plain")), {"Plain Silk": 2})
        self.umbra.refresh_from_db()
        self.assertEqual(self.umbra.quantity, 3)

        fine = self._make("Night", f" using=#{self.umbra.pk}")
        self.assertEqual(self._made_of(fine), {"Umbra": 2})
        self.assertIn("Umbra Gown.", self.telnet(self.seren, "look Night"))
        self.assertIn("Umbra Gown.", self._row(fine)["crafted_provenance"])

    def test_silk_with_no_quality_goes_before_the_same_silk_with_one(self) -> None:
        self.plain.quality_tier = QualityTierFactory(name="Masterwork", sort_order=9)
        self.plain.save()
        untiered = self._carried(self.plain.template, quantity=2)
        self._make("Plain")
        self.assertEqual(
            list(ItemInstance.objects.filter(pk__in=(self.plain.pk, untiered.pk))), [self.plain]
        )

    def test_a_result_that_uses_nothing_up_records_no_material(self) -> None:
        recipe = CraftingRecipe.objects.get(output_item_template=self.gown)
        for row in (*recipe.consequence_rows.all(), recipe):
            field = "default_cost_consumption" if row is recipe else "cost_consumption"
            setattr(row, field, CostConsumption.NONE)
            row.save(update_fields=[field])
        gown = self._make("Night", f" using=#{self.umbra.pk}")
        self.umbra.refresh_from_db()
        self.assertEqual(self.umbra.quantity, 3)
        self.assertEqual(self._made_of(gown), {})

    def test_a_material_the_recipe_cannot_use_is_refused_and_nothing_is_spent(self) -> None:
        said = self.telnet(self.seren, f"craft create Gown name=Odd using=#{self.ruby.pk}")
        self.assertIn("Invalid material for recipe.", said)
        self.assertFalse(ItemInstance.objects.filter(custom_name="Odd").exists())
        self.plain.refresh_from_db()
        self.assertEqual(self.plain.quantity, 2)

    def test_the_web_offers_the_stacks_and_a_short_pick_is_refused(self) -> None:
        web = self.api_as(self.seren)
        quote = web.get("/api/items/crafting/create/quote/", {"template": self.gown.pk})
        self.assertEqual(quote.status_code, 200, quote.content)
        [silk] = quote.json()["costs"]["materials"]
        self.assertEqual(
            silk["choices"],
            [
                {"id": self.plain.pk, "name": "Plain Silk", "quantity": 2},
                {"id": self.umbra.pk, "name": "Umbra", "quantity": 3},
            ],
        )
        order = {"template": self.gown.pk, "custom_name": "Patchwork"}
        with force_check_outcome(self.ok):
            made = web.post(
                "/api/items/crafting/create/",
                {**order, "materials": [self.umbra.pk]},
                format="json",
            )
            self.assertEqual(made.status_code, 201, made.content)
            # One bolt of Umbra is left, and the recipe wants two: never topped up unasked.
            short = web.post(
                "/api/items/crafting/create/",
                {**order, "materials": [self.umbra.pk]},
                format="json",
            )
            self.assertEqual(short.status_code, 400, short.content)
            both = web.post(
                "/api/items/crafting/create/",
                {**order, "custom_name": "Both", "materials": [self.umbra.pk, self.plain.pk]},
                format="json",
            )
        self.assertEqual(both.status_code, 201, both.content)
        self.assertEqual(
            self._made_of(ItemInstance.objects.get(custom_name="Both")),
            {"Umbra": 1, "Plain Silk": 1},
        )

    def test_a_ruby_adorns_the_gown_for_good(self) -> None:
        gown = self._make("Night", f" using=#{self.umbra.pk}")
        self.assertEqual(self._row(gown)["gem_room"], 1)
        self.assertTrue(self._row(self.ruby)["can_adorn"])
        for line, reply in (
            (f"craft set #{self.plain.pk} into #{gown.pk}", "That cannot adorn a piece."),
            (f"craft set #{self.ruby.pk} into #{self.plain.pk}", "There is no room"),
        ):
            self.assertIn(reply, self.telnet(self.seren, line))
        self.assertIn(
            "You adorned Night with Ruby.",
            self.telnet(self.seren, f"craft set #{self.ruby.pk} into #{gown.pk}"),
        )
        self.assertIn("Adorned with a Ruby.", self.telnet(self.seren, "look Night"))
        self.assertEqual(self._row(gown)["gem_room"], 0)
        # The stone is in the gown, not still in her pack.
        page = self.api_as(self.seren).get("/api/items/inventory/", {"character": self.seren.pk})
        self.assertNotIn(self.ruby.pk, [row["id"] for row in page.json()["results"]])
        self.assertNotIn("Ruby", self.telnet(self.seren, "inventory"))

    def test_lace_adorns_the_gown_beside_a_ruby(self) -> None:
        self.gown.adornment_capacity = 2
        self.gown.save()
        lace = self._carried(ItemTemplateFactory(name="Lace", value=500), quantity=1)
        lace.quality_tier = QualityTierFactory(name="Twice as fine", stat_multiplier=Decimal(2))
        lace.save()
        gown = self._make("Plain")
        line, url = f"craft set #{lace.pk} into #{gown.pk}", f"/api/items/inventory/{gown.pk}/"
        self.assertFalse(self._row(lace)["can_adorn"])
        self.assertIn("That cannot adorn a piece.", self.telnet(self.seren, line))

        lace.template.can_adorn = True  # staff tick it
        lace.template.save()
        self.assertTrue(self._row(lace)["can_adorn"])
        self.assertIn("You adorned Plain with Lace.", self.telnet(self.seren, line))
        done = self.api_as(self.seren).post(f"{url}set-gem/", {"gem": self.ruby.pk}, format="json")
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual(done.json()["gem_room"], 0)
        self.assertIn("Adorned with Lace and a Ruby.", self.telnet(self.seren, "look Plain"))
        # 2 bolts at 100, lace at 500 doubled by its quality, a ruby at 1000 tripled by its size.
        self.assertEqual(self._prestige_wearing(gown), 42)

    def test_recycling_hands_back_lace_one_by_one_and_wool_in_a_stack(self) -> None:
        recipe = CraftingRecipe.objects.get(output_item_template=self.gown)
        for name, can_adorn in (("Lace", True), ("Wool", False)):
            material = ItemTemplateFactory(
                name=name, is_stackable=True, max_stack_size=20, can_adorn=can_adorn
            )
            CraftingMaterialRequirementFactory(recipe=recipe, item_template=material, quantity=4)
            self._carried(material, quantity=4)
        gown = self._make("Night")
        recycled = self.api_as(self.seren).post(f"/api/items/inventory/{gown.pk}/recycle/")
        self.assertEqual(recycled.status_code, 200, recycled.content)

        page = self.api_as(self.seren).get("/api/items/inventory/", {"character": self.seren.pk})
        rows = [(row["template"]["name"], row["quantity"]) for row in page.json()["results"]]
        self.assertEqual(rows.count(("Lace", 1)), 2)
        self.assertEqual([row for row in rows if row[0] == "Wool"], [("Wool", 2)])

    def test_a_trophy_in_a_gown_is_not_recycled_without_a_gm(self) -> None:
        bone = self._carried(ItemTemplateFactory(name="Bone", can_adorn=True), quantity=1)
        bone.legend_deeds.add(LegendEntryFactory(is_active=True))
        gown = self._make("Night")
        self.telnet(self.seren, f"craft set #{bone.pk} into #{gown.pk}")
        recycled = self.api_as(self.seren).post(f"/api/items/inventory/{gown.pk}/recycle/")
        self.assertEqual(recycled.status_code, 400, recycled.content)
        self.assertIsNone(ItemInstance.objects.get(pk=gown.pk).destroyed_at)

    def test_two_pieces_of_lace_read_as_lace(self) -> None:
        self.gown.adornment_capacity = 2
        self.gown.save()
        lace = ItemTemplateFactory(name="Lace", can_adorn=True)
        gown = self._make("Night")
        for _ in range(2):
            piece = self._carried(lace, quantity=1)
            self.telnet(self.seren, f"craft set #{piece.pk} into #{gown.pk}")
        self.assertIn("Adorned with Lace.", self.telnet(self.seren, "look Night"))

    def test_the_web_sets_a_gem_only_for_the_one_holding_both(self) -> None:
        gown = self._make("Night")
        url = f"/api/items/inventory/{gown.pk}/set-gem/"
        body = {"gem": self.ruby.pk}
        self.assertEqual(self.api_as(self.stranger).post(url, body, format="json").status_code, 404)
        self.ruby.holder_character_sheet = self.stranger.sheet_data
        self.ruby.save(update_fields=["holder_character_sheet"])
        self.assertEqual(self.api_as(self.seren).post(url, body, format="json").status_code, 400)
        self.ruby.holder_character_sheet = self.sheet
        self.ruby.save(update_fields=["holder_character_sheet"])
        done = self.api_as(self.seren).post(url, body, format="json")
        self.assertEqual(done.status_code, 200, done.content)
        self.assertIn("Adorned with a Ruby.", done.json()["crafted_provenance"])

    def test_a_stolen_ruby_taken_back_leaves_the_gown(self) -> None:
        OwnershipEvent.objects.create(
            item_instance=self.ruby,
            event_type=OwnershipEventType.STOLEN,
            from_character_sheet=self.stranger.sheet_data,
            to_character_sheet=self.sheet,
        )
        gown = self._make("Night")
        plain_worth = self._prestige_wearing(gown)
        self.telnet(self.seren, f"craft set #{self.ruby.pk} into #{gown.pk}")
        self.assertEqual(self._prestige_wearing(gown), plain_worth + 30)

        claims, client = "/api/items/reclamation-claims/", self.api_as(self.stranger)
        claim = client.post(f"{claims}file/", {"item": self.ruby.pk}, format="json").json()["id"]
        client.post(f"{claims}{claim}/advance/", {}, format="json")
        taken = client.post(f"{claims}{claim}/take-back/", {}, format="json")
        self.assertEqual(taken.status_code, 200, taken.content)
        self.assertIn("Ruby", self.telnet(self.stranger, "inventory"))
        self.assertNotIn("Ruby", self.telnet(self.seren, "look Night"))
        self.assertEqual(self._row(gown)["gem_room"], 1)
        self.assertEqual(self._prestige_wearing(gown), plain_worth)

    def test_a_ruby_set_into_a_gown_is_off_the_trading_table(self) -> None:
        gown = self._make("Night")
        session = TradeSession.objects.create(
            initiator_sheet=self.sheet,
            counterparty_sheet=self.stranger.sheet_data,
            status=TradeSession.Status.ACTIVE,
        )
        TradeItemStake.objects.create(
            session=session, item_instance=self.ruby, offered_by_sheet=self.sheet
        )
        self.telnet(self.seren, f"craft set #{self.ruby.pk} into #{gown.pk}")
        self.assertFalse(TradeItemStake.objects.filter(item_instance=self.ruby).exists())

    def test_fine_silk_and_a_ruby_are_worth_prestige(self) -> None:
        plain = self._make("Plain")
        fine = self._make("Night", f" using=#{self.umbra.pk}")
        self.assertEqual(self._prestige_wearing(plain), 2)  # 2 bolts at 100
        self.assertEqual(self._prestige_wearing(fine), 100)  # 2 bolts at 5000
        self.telnet(self.seren, f"craft set #{self.ruby.pk} into #{fine.pk}")
        self.assertEqual(self._prestige_wearing(fine), 130)  # and a ruby at 1000, tripled
        grant_lever(self.sheet, GEAR_PERCENT_CATEGORY_NAME, FINE_MATERIALS_TARGET_NAME, 50)
        self.assertEqual(self._prestige_wearing(fine), 195)

    def test_a_card_on_fine_materials_counts_for_the_gown_already_worn(self) -> None:
        effect = DistinctionEffectFactory(
            target=lever_target(GEAR_PERCENT_CATEGORY_NAME, FINE_MATERIALS_TARGET_NAME),
            value_per_rank=50,
        )
        self._make("Night", f" using=#{self.umbra.pk}")
        self.telnet(self.seren, "wear Night")
        persona = self.sheet.primary_persona
        self.assertEqual(persona.prestige_from_items, 100)
        card = grant_distinction(self.sheet, effect.distinction, origin=DistinctionOrigin.GAMEPLAY)
        self.assertEqual(persona.prestige_from_items, 150)
        delete_character_distinction(card)
        self.assertEqual(persona.prestige_from_items, 100)
