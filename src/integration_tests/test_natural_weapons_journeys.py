"""Journeys for natural weapons (#4898, slice 4 of #4844).

A gift may name a natural weapon: staff point the Khati Claws gift at the "Khati Claws" item
template, an Unarmed weapon worn at the skin layer of both hands with base damage 5. A
character who gains the gift (at creation, or later) gets the claws made and equipped once.
They are part of the body: unequipping, dropping, giving, stealing or trading them is refused
with "That is part of the body and cannot be removed.", and undressing leaves them on. They
sit beside worn gear, since a slot is a region and a layer: a sword in the right hand and
gloves on both hands go on at the base layer while the claws stay on. They cover no skin, so
the hands still feel the sun.

In a fight (``_StrikeField``, the Strike journeys' Steading) the claws are a Strike weapon
listed before bare hands, rolled on "Unarmed Attack", and a landed Strike deals the claws'
own damage: more than the same Strike with bare hands, both rolled at Success. A Wolf
facet on the claws, with a Wolf thread at level 10 and "+2 Strike: base damage" on the
facet, adds to it: the claws take enchantments through the ordinary facet path.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB

from integration_tests.harness import JourneyCase
from integration_tests.test_strike_journeys import _StrikeField
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.combat.models import CombatOpponent
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.services.declarations.strike import strike_weapon_options
from world.combat.test_helpers import seed_damage_levels
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import (
    ItemFacetFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.items.models import EquippedItem, ItemInstance
from world.items.services.appearance import covered_regions
from world.magic.constants import GiftKind, TargetKind
from world.magic.factories import FacetFactory, GiftFactory, ResonanceFactory, ThreadFactory
from world.magic.models import FacetEffectBonus
from world.magic.specialization.services import grant_gift_to_character
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, ManeuverEffectKey
from world.mechanics.factories import ModifierTargetFactory
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.mechanics.models import ModifierCategory
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.species.factories import SpeciesGiftGrantFactory

CLAWS = "Khati Claws"
CLAWS_DAMAGE = 5
REFUSED = "That is part of the body and cannot be removed."
IN_THE_WAY = "Something that is part of the body is already there."
HANDS = (BodyRegion.LEFT_HAND, BodyRegion.RIGHT_HAND)


def clawed_gift():
    """The Khati Claws gift, naming an Unarmed template at the skin layer of both hands."""
    template = ItemTemplateFactory(
        name=CLAWS,
        gear_archetype=GearArchetype.UNARMED,
        base_weapon_damage=CLAWS_DAMAGE,
        # A weapon deals damage at its own level (#5424): without one it adds nothing.
        item_level=1,
        facet_capacity=1,
    )
    for region in HANDS:
        TemplateSlotFactory(
            template=template, body_region=region, equipment_layer=EquipmentLayer.SKIN
        )
    template.__dict__.pop("cached_slots", None)
    gift = GiftFactory(name="Khati Claws", kind=GiftKind.MINOR, natural_weapon_template=template)
    gift.resonances.add(ResonanceFactory())
    return gift


def claws_of(sheet) -> list[ItemInstance]:
    """The natural weapons ``sheet`` holds: claws made by the gift, never a plain copy."""
    return list(
        ItemInstance.objects.in_play().filter(
            holder_character_sheet=sheet, template__name=CLAWS, natural_weapon_gift__isnull=False
        )
    )


def ordinary_copy(character, gift) -> ItemInstance:
    """A plain pair of the gift's claws template, bought or crafted: carried, not worn."""
    from evennia_extensions.factories import ObjectDBFactory
    from world.items.factories import ItemInstanceFactory

    return ItemInstanceFactory(
        template=gift.natural_weapon_template,
        game_object=ObjectDBFactory(db_key="Trophy Claws", location=character),
        holder_character_sheet=character.sheet_data,
    )


def worn_slots(sheet, item: ItemInstance) -> set[tuple[str, str]]:
    return set(
        EquippedItem.objects.filter(character=sheet, item_instance=item).values_list(
            "body_region", "equipment_layer"
        )
    )


def hand_wear(character, name: str, *, layer: str) -> ItemInstance:
    """A pair of gloves (or any two-handed hand item) in ``character``'s inventory."""
    from evennia_extensions.factories import ObjectDBFactory
    from world.items.factories import ItemInstanceFactory

    template = ItemTemplateFactory(name=name)
    for region in HANDS:
        TemplateSlotFactory(template=template, body_region=region, equipment_layer=layer)
    template.__dict__.pop("cached_slots", None)
    return ItemInstanceFactory(
        template=template,
        game_object=ObjectDBFactory(db_key=name, location=character),
        holder_character_sheet=character.sheet_data,
    )


class ClawsAtCreation(FinalizationTestMixin, JourneyCase):
    """A Khati finishes character creation with her claws on."""

    def setUp(self) -> None:
        super().setUp()
        from evennia.accounts.models import AccountDB

        self._flush_common_caches()
        self.account = AccountDB.objects.create_user("clawplayer", "claw@test.com", "pw")
        self._setup_finalization_base(self, prefix="Khati", height_min=700, height_max=800)
        # Not ``self.gift``: the mixin's own Major gift lives there.
        SpeciesGiftGrantFactory(species=self.species, gift=clawed_gift())

    def test_finalize_makes_the_claws_equipped_and_strikeable(self) -> None:
        draft = self._create_base_draft(first_name="Ysmay")

        character = finalize_character(draft, add_to_roster=True)

        sheet = character.sheet_data
        (claws,) = claws_of(sheet)
        self.assertEqual(claws.game_object.location, character)
        self.assertEqual(
            worn_slots(sheet, claws), {(region, EquipmentLayer.SKIN) for region in HANDS}
        )
        character.equipped_items.invalidate()
        self.assertEqual(
            [(w.name, w.gear_archetype) for w in strike_weapon_options(character)],
            [(CLAWS, GearArchetype.UNARMED), ("bare hands", GearArchetype.UNARMED)],
        )


class GainingTheGiftInPlay(JourneyCase):
    """Hobb, clawless, gains the Khati Claws gift by being taught or by a staff species edit."""

    def setUp(self) -> None:
        super().setUp()
        seed_pool_and_cap_lanes()
        self.room = self.make_room("The Academy Yard")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.sheet = self.hobb.sheet_data
        self.gift = clawed_gift()

    def test_learning_a_technique_from_the_gift_grants_the_claws_once(self) -> None:
        from world.action_points.models import ActionPointPool
        from world.magic.factories import (
            GiftUnlockFactory,
            TechniqueFactory,
            TechniqueTeachingOfferFactory,
        )
        from world.progression.models.rewards import ExperiencePointsData
        from world.roster.factories import RosterTenureFactory

        ExperiencePointsData.objects.get_or_create(
            account=self.account_of(self.hobb), defaults={"total_earned": 100, "total_spent": 0}
        )
        unlock = GiftUnlockFactory(gift=self.gift, xp_cost=10)
        teacher = RosterTenureFactory()
        for character in (self.hobb, teacher.character):
            pool = ActionPointPool.get_or_create_for_character(character)
            pool.current = 200
            pool.save()
        rake, swipe = (
            TechniqueTeachingOfferFactory(
                teacher=teacher,
                technique=TechniqueFactory(gift=self.gift, name=name),
                learn_ap_cost=5,
                banked_ap=1,
            )
            for name in ("Rake", "Swipe")
        )

        self.telnet(self.hobb, f"learn gift {unlock.pk}")
        self.assertEqual(claws_of(self.sheet), [])
        self.telnet(self.hobb, f"learn technique {rake.pk}")

        (claws,) = claws_of(self.sheet)
        self.assertEqual(
            worn_slots(self.sheet, claws), {(region, EquipmentLayer.SKIN) for region in HANDS}
        )
        self.telnet(self.hobb, f"learn technique {swipe.pk}")
        self.assertEqual(claws_of(self.sheet), [claws])

    def test_gaining_the_gift_makes_its_own_claws_beside_an_owned_copy(self) -> None:
        copy = ordinary_copy(self.hobb, self.gift)

        grant_gift_to_character(self.sheet, self.gift)

        (claws,) = claws_of(self.sheet)
        self.assertNotEqual(claws, copy)
        self.assertEqual(
            worn_slots(self.sheet, claws), {(region, EquipmentLayer.SKIN) for region in HANDS}
        )
        self.assertEqual(worn_slots(self.sheet, copy), set())
        copy.refresh_from_db()
        self.assertIsNone(copy.natural_weapon_gift)

    def test_a_staff_species_edit_grants_the_claws_once(self) -> None:
        from evennia_extensions.factories import AccountFactory
        from world.species.factories import SpeciesFactory

        khati = SpeciesFactory(name="Khati")
        SpeciesGiftGrantFactory(species=khati, gift=self.gift)
        staff = self.api(AccountFactory(is_staff=True))
        url = f"/api/character-sheets/{self.sheet.pk}/staff-edit/"

        response = staff.patch(url, {"species": khati.pk}, format="json")

        self.assertEqual(response.status_code, 200, response.content)
        (claws,) = claws_of(self.sheet)
        self.assertEqual(claws.game_object.location, self.hobb)
        self.assertEqual(
            worn_slots(self.sheet, claws), {(region, EquipmentLayer.SKIN) for region in HANDS}
        )
        again = staff.patch(url, {"species": khati.pk}, format="json")
        self.assertEqual(again.status_code, 200, again.content)
        self.assertEqual(claws_of(self.sheet), [claws])


class _ClawedField(_StrikeField):
    """Hobb at the Steading gains the Khati Claws gift (a path or species grant in play)."""

    def setUp(self) -> None:
        super().setUp()
        self.gift = clawed_gift()
        grant_gift_to_character(self.sheet, self.gift)
        (self.claws,) = claws_of(self.sheet)
        self.hobb.equipped_items.invalidate()
        self.wren = self.make_player("Wren", room=self.steading)

    def assert_still_clawed(self) -> None:
        self.assertEqual(claws_of(self.sheet), [self.claws])
        self.assertEqual(self.claws.game_object.location, self.hobb)
        self.assertEqual(
            worn_slots(self.sheet, self.claws),
            {(region, EquipmentLayer.SKIN) for region in HANDS},
        )


class GainingTheGift(_ClawedField):
    def test_gaining_it_again_makes_no_second_pair(self) -> None:
        grant_gift_to_character(self.sheet, self.gift)

        self.assert_still_clawed()

    def test_the_claws_cover_no_skin(self) -> None:
        self.assertEqual(covered_regions(self.hobb) & set(HANDS), set())
        gloves = hand_wear(self.hobb, "Kid Gloves", layer=EquipmentLayer.BASE)
        self.assertIn("You equip Kid Gloves.", self.telnet(self.hobb, "wear Kid Gloves"))

        self.hobb.equipped_items.invalidate()
        self.assertEqual(covered_regions(self.hobb) & set(HANDS), set(HANDS))
        self.assertEqual(
            worn_slots(self.sheet, gloves), {(region, EquipmentLayer.BASE) for region in HANDS}
        )
        self.assert_still_clawed()


class TheClawsNeverComeOff(_ClawedField):
    def test_telnet_remove_drop_and_give_are_refused(self) -> None:
        self.assertIn(REFUSED, self.telnet(self.hobb, f"remove {CLAWS}"))
        self.assertIn(REFUSED, self.telnet(self.hobb, f"drop {CLAWS}"))
        self.assertIn(REFUSED, self.telnet(self.hobb, f"give {CLAWS} to Wren"))

        self.assert_still_clawed()

    def test_web_unequip_drop_and_give_are_refused(self) -> None:
        target = {"kind": "items", "target_id": self.claws.pk}
        for key, extra in (
            ("unequip", {}),
            ("drop", {}),
            ("give", {"recipient_persona_id": self.wren.sheet_data.primary_persona.pk}),
        ):
            result = self.web(self.hobb, key, menu_target=target, **extra)
            self.assertFalse(result.detail.success, key)
            self.assertEqual(result.detail.message, REFUSED, key)

        self.assert_still_clawed()

    def test_nobody_steals_them(self) -> None:
        # Worn gear on a standing character is never on a thief's menu, so Wren is told
        # the claws are not there to take; the natural weapon refusal sits behind that.
        result = self.web(
            self.wren,
            "steal",
            menu_target={"kind": "items", "target_id": self.claws.pk},
            labels={"menu_target": "claws"},
        )

        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, "'claws' not found.")
        self.assert_still_clawed()

    def test_they_cannot_go_on_the_trade_table(self) -> None:
        proposed = self.web(self.hobb, "propose_trade", target=self.wren.pk)
        self.assertTrue(proposed.detail.success, proposed.detail.message)
        session_id = proposed.detail.data["session_id"]
        accepted = self.web(self.wren, "accept_trade", session_id=session_id)
        self.assertTrue(accepted.detail.success, accepted.detail.message)

        staged = self.web(
            self.hobb, "stage_trade_item", session_id=session_id, target=self.claws.game_object.pk
        )

        self.assertFalse(staged.detail.success)
        self.assertIn(REFUSED, staged.detail.message)
        self.assert_still_clawed()

    def test_undressing_leaves_them_on(self) -> None:
        gloves = hand_wear(self.hobb, "Kid Gloves", layer=EquipmentLayer.BASE)
        self.telnet(self.hobb, "wear Kid Gloves")

        self.telnet(self.hobb, "undress")

        self.assertEqual(worn_slots(self.sheet, gloves), set())
        self.assert_still_clawed()

    def test_a_sword_in_hand_goes_on_beside_them(self) -> None:
        sword = self.equip_sword()

        self.assert_still_clawed()
        self.hobb.equipped_items.invalidate()
        self.assertEqual(
            [w.item_instance for w in strike_weapon_options(self.hobb)],
            [self.claws, sword, None],
        )

    def test_an_ordinary_copy_of_the_template_drops_and_gives_like_any_gear(self) -> None:
        dropped_copy = ordinary_copy(self.hobb, self.gift)
        given_copy = ordinary_copy(self.hobb, self.gift)

        dropped = self.web(
            self.hobb, "drop", menu_target={"kind": "items", "target_id": dropped_copy.pk}
        )
        given = self.web(
            self.hobb,
            "give",
            menu_target={"kind": "items", "target_id": given_copy.pk},
            recipient_persona_id=self.wren.sheet_data.primary_persona.pk,
        )

        self.assertTrue(dropped.detail.success, dropped.detail.message)
        self.assertEqual(dropped_copy.game_object.location, self.steading)
        self.assertTrue(given.detail.success, given.detail.message)
        given_copy.refresh_from_db()
        self.assertEqual(given_copy.holder_character_sheet, self.wren.sheet_data)
        self.assert_still_clawed()

    def test_staff_removing_the_gift_through_the_api_takes_the_claws(self) -> None:
        from world.magic.models import CharacterGift

        row = CharacterGift.objects.get(character=self.sheet, gift=self.gift)
        claw_object_id = self.claws.game_object_id

        from evennia_extensions.factories import AccountFactory

        # Writing a gift row is staff work (a player's DELETE is refused).
        response = self.api(AccountFactory(is_staff=True)).delete(
            f"/api/magic/character-gifts/{row.pk}/"
        )

        self.assertEqual(response.status_code, 204, response.content)
        self.assertEqual(claws_of(self.sheet), [])
        self.assertFalse(EquippedItem.objects.filter(character=self.sheet).exists())
        self.assertFalse(ObjectDB.objects.filter(pk=claw_object_id, db_location=self.hobb).exists())

    def test_nothing_else_takes_their_layer(self) -> None:
        hand_wear(self.hobb, "Henna Gloves", layer=EquipmentLayer.SKIN)

        self.assertIn(IN_THE_WAY, self.telnet(self.hobb, "wear Henna Gloves"))

        self.assert_still_clawed()


class StrikingWithClaws(_ClawedField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_the_turn_panel_lists_the_claws_before_bare_hands(self) -> None:
        response = self.api(self.account_of(self.hobb)).get(f"/api/combat/{self.encounter.pk}/")

        self.assertEqual(response.status_code, 200, response.content)
        own = next(
            p for p in response.json()["participants"] if p["character_sheet_id"] == self.sheet.pk
        )
        self.assertEqual(
            own["strike_weapons"],
            [
                {
                    "item_instance_id": self.claws.pk,
                    "name": CLAWS,
                    "gear_kind": "Unarmed",
                    "strike_skill": "Unarmed Combat",
                    "thrown": False,
                    "damage_share": None,
                },
                {
                    "item_instance_id": None,
                    "name": "bare hands",
                    "gear_kind": "Unarmed",
                    "strike_skill": "Unarmed Combat",
                    "thrown": False,
                    "damage_share": None,
                },
            ],
        )

    def test_a_claw_strike_rolls_unarmed_and_deals_the_claws_damage(self) -> None:
        bare_hands, _rolled = self.strike_and_resolve("Success", "Success")
        begin_declaration_phase(self.encounter)

        damage, rolled = self.strike_and_resolve("Success", "Success", weapon_id=self.claws.pk)

        self.assertGreater(damage, bare_hands)
        self.assertEqual([roll["check_type"] for roll in rolled], [self.unarmed, self.unarmed])

    def test_telnet_strikes_with_the_claws(self) -> None:
        told = self.telnet(self.hobb, f"strike bandit with {CLAWS}")

        self.assertIn(f"You ready a strike at Bandit with your {CLAWS}.", told)

    def test_the_room_hears_the_claws_named_with_no_article(self) -> None:
        wren = self.wren
        self.connect_telnet(self.hobb)
        self.connect_telnet(wren)
        self.watch(wren)
        self.telnet(self.hobb, f"strike bandit with {CLAWS}")

        with (
            self.captureOnCommitCallbacks(execute=True),
            self.forced_rolls("Success", "Success"),
        ):
            resolve_round(self.encounter)

        dealt = 200 - CombatOpponent.objects.get(pk=self.bandit.pk).health
        self.assertGreater(dealt, 0)
        self.assertTold(self.hobb, f"You strike Bandit with your {CLAWS}.")
        self.assertTold(wren, f"Hobb strikes Bandit with {CLAWS}. A fair hit: {dealt} damage.")
        self.assertNotTold(wren, f"with a {CLAWS}")

    def test_a_facet_on_the_claws_reaches_the_strike(self) -> None:
        without_the_facet, _rolled = self.strike_and_resolve(
            "Success", "Success", weapon_id=self.claws.pk
        )
        begin_declaration_phase(self.encounter)
        wolf = FacetFactory(name="Wolf")
        ItemFacetFactory(item_instance=self.claws, facet=wolf)
        ThreadFactory(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.FACET,
            target_facet=wolf,
            target_trait=None,
            level=10,
        )
        self.hobb.threads.invalidate()
        target = ModifierTargetFactory(
            category=ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME),
            name="Strike: base damage",
            scope_maneuver_effect=get_maneuver_effect(ManeuverEffectKey.STRIKE_BASE_DAMAGE),
        )
        seed_pool_and_cap_lanes()
        FacetEffectBonus.objects.create(facet=wolf, target=target, amount_tenths=2)
        self.hobb.equipped_items.invalidate()
        # The first strike read the claws' facets (none); the claws row remembers them.
        self.claws.__dict__.pop("cached_item_facets", None)

        damage, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=self.claws.pk)

        self.assertGreater(damage, without_the_facet)


class AnNpcCopyTakesTheClawsWithTheGift(JourneyCase):
    """Ravenna's two story NPCs: copying Powers moves the gift, and its claws, with it."""

    def setUp(self) -> None:
        super().setUp()
        from world.gm.constants import GMLevel
        from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
        from world.roster.models import RosterEntry

        seed_default_gm_level_caps()
        self.room = self.make_room("Low Gate")
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.owner = self.account_of(self.ravenna)
        GMProfileFactory(account=self.owner, level=GMLevel.JUNIOR)
        entries = []
        for name in ("Captain Vael", "Mirelle"):
            minted = self.web(self.ravenna, "mint_story_npc", name=name)
            self.assertTrue(minted.detail.success, minted.detail.message)
            entries.append(RosterEntry.objects.get(pk=minted.detail.data["roster_entry_id"]))
        self.vael, self.mirelle = entries
        self.gift = clawed_gift()
        grant_gift_to_character(self.vael.character_sheet, self.gift)

    def copy_powers(self, source, target) -> None:
        response = self.api(self.owner).post(
            f"/api/roster/npcs/{target.pk}/copy-section/",
            {"source_entry": source.pk, "section": "powers"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_copying_powers_without_the_gift_takes_the_claws_away(self) -> None:
        sheet = self.vael.character_sheet
        (claws,) = claws_of(sheet)
        claw_object_id = claws.game_object_id

        self.copy_powers(self.mirelle, self.vael)

        self.assertEqual(claws_of(sheet), [])
        self.assertFalse(EquippedItem.objects.filter(character=sheet).exists())
        self.assertFalse(
            ObjectDB.objects.filter(pk=claw_object_id, db_location=sheet.character).exists()
        )

    def test_copying_powers_with_the_gift_gives_the_claws(self) -> None:
        self.copy_powers(self.vael, self.mirelle)

        (claws,) = claws_of(self.mirelle.character_sheet)
        self.assertEqual(
            worn_slots(self.mirelle.character_sheet, claws),
            {(region, EquipmentLayer.SKIN) for region in HANDS},
        )
        self.assertEqual(len(claws_of(self.vael.character_sheet)), 1)


class OfferingTheClaws(JourneyCase):
    """Ysmay, clawed, worships Ombrin at its shrine: her claws are not hers to give up."""

    def setUp(self) -> None:
        super().setUp()
        from evennia_extensions.factories import RoomProfileFactory
        from world.checks.factories import CheckTypeFactory
        from world.worship.factories import ShrineDetailsFactory, WorshippedBeingFactory
        from world.worship.invocation_services import get_devotion_config
        from world.worship.models import WorshipDeclaration

        self.room = self.make_room("The Shrine of Ombrin")
        profile = RoomProfileFactory(objectdb=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.ombrin = WorshippedBeingFactory(name="Ombrin", resonance_pool=100)
        ShrineDetailsFactory(feature_instance__room_profile=profile, being=self.ombrin)
        WorshipDeclaration.objects.create(character_sheet=self.sheet, public_being=self.ombrin)
        config = get_devotion_config()
        config.invocation_check_type = CheckTypeFactory()
        config.save(update_fields=["invocation_check_type"])
        grant_gift_to_character(self.sheet, clawed_gift())
        (self.claws,) = claws_of(self.sheet)

    def assert_claws_kept(self) -> None:
        self.assertEqual(claws_of(self.sheet), [self.claws])
        self.assertEqual(
            worn_slots(self.sheet, self.claws),
            {(region, EquipmentLayer.SKIN) for region in HANDS},
        )
        self.ombrin.refresh_from_db()
        self.assertEqual(self.ombrin.resonance_pool, 100)

    def test_sacrificing_them_at_the_shrine_is_refused(self) -> None:
        told = self.telnet(self.ysmay, f"sacrifice {CLAWS}")

        self.assertIn(REFUSED, told)
        self.assert_claws_kept()

    def test_offering_them_in_a_ceremony_is_refused(self) -> None:
        from world.ceremonies.constants import CeremonyTypeKey
        from world.ceremonies.factories import CeremonyTypeFactory
        from world.ceremonies.models import CeremonyOffering

        CeremonyTypeFactory(key=CeremonyTypeKey.BLESSING, name="Blessing")
        self.telnet(self.ysmay, "ceremony/blessing")

        told = self.telnet(self.ysmay, f"ceremony/offering {CLAWS}")

        self.assertIn(REFUSED, told)
        self.assertFalse(CeremonyOffering.objects.exists())
        self.assert_claws_kept()


class TheClawsOnTheSheet(JourneyCase):
    """Hobb opens his own sheet and finds his claws; a stranger's copy of it has none."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Academy Yard")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.sheet = self.hobb.sheet_data
        self.stranger = self.make_player("Wren", room=self.room)
        self.gift = clawed_gift()

    def sheet_as(self, character) -> dict:
        response = self.api(self.account_of(character)).get(
            f"/api/character-sheets/{self.sheet.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_a_species_gift_shows_its_claws_with_damage_and_runes(self) -> None:
        from world.conditions.factories import DamageTypeFactory
        from world.magic.constants import AcquisitionOrigin

        template = self.gift.natural_weapon_template
        template.weapon_damage_type = DamageTypeFactory(name="Slashing")
        template.save(update_fields=["weapon_damage_type"])
        grant_gift_to_character(self.sheet, self.gift, origin=AcquisitionOrigin.SPECIES_GRANT)
        (claws,) = claws_of(self.sheet)
        ItemFacetFactory(item_instance=claws, facet=FacetFactory(name="Keenness"))

        data = self.sheet_as(self.hobb)

        self.assertEqual(
            data["natural_weapons"],
            [
                {
                    "id": claws.pk,
                    "name": CLAWS,
                    "gift_name": "Khati Claws",
                    "from_species": True,
                    "damage": CLAWS_DAMAGE,
                    "damage_type": "Slashing",
                    "facets": ["Keenness"],
                    "facets_used": 1,
                    "facet_capacity": 1,
                }
            ],
        )
        self.assertNotIn(CLAWS, [row["name"] for row in data["worn"]])

    def test_a_gift_learned_in_play_names_the_gift_and_no_facets(self) -> None:
        grant_gift_to_character(self.sheet, self.gift)

        (row,) = self.sheet_as(self.hobb)["natural_weapons"]

        self.assertFalse(row["from_species"])
        self.assertEqual((row["facets"], row["facets_used"]), ([], 0))

    def test_a_stranger_reads_no_weapon_block_and_nothing_worn(self) -> None:
        grant_gift_to_character(self.sheet, self.gift)

        data = self.sheet_as(self.stranger)

        self.assertEqual(data["natural_weapons"], [])
        self.assertEqual(data["worn"], [])
