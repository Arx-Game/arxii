"""Journeys for thrown weapons, enchanted Strikes and armor in a fight (#5026).

Hobb carries a parrying dagger that can also be thrown. In a fight at the Steading the
positions run Lane - Barn - Yard: Hobb stands in the Lane, a bandit archer in the Yard, two
positions away. Every roll is forced to the outcome a test names, in the order the Strike
rolls them: the technique roll (an enchanted Strike only), the hit roll, the damage roll.

Damage is read from levels (#5424): the attacker's own level, the weapon's level and the
technique's size, read inside the damage range, less the target's toughness. A weapon adds
damage only when it has a level of its own. So the journeys name relations, not damage numbers:

* The dagger is a level 2 weapon. A throw deals the catalog's "Strike: thrown damage" share of
  it, 75 percent to start. It reaches anywhere in the room and rolls Thrown Combat; a slash
  cannot reach two positions. The dagger is still equipped after the throw.
* "Wreathe the blade" is a weapon technique: one Fire profile that uses the weapon, costing 4
  anima, with a Moderate Strike to-hit size. The to-hit table here holds 2 for a Moderate
  modifier at level 1, and every cast is level 1. On a Success technique roll it adds +2 to
  hit and a fire part to the damage; the steel stays physical.
* A failed technique roll still costs the 4 anima; it adds nothing, and the Strike lands as
  a plain throw.
* With 2 anima and a 4-anima enchantment the Strike still goes off: the overspend is a
  deficit of 2 and anima ends at 0, never a refusal.
* A boss is harder to hurt than an ordinary opponent until its break window opens, and a
  hero-killer harder still: the opponent's tier is part of its toughness.
* A player's worn armor with a level of its own is part of her toughness, so the same blow
  does less to her than it would unarmored.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import tag

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.test_combat_style_journeys import STYLE, _give_style, _style
from integration_tests.test_defense_style_journeys import (
    HEALTH,
    RollsInTurn,
    _TheYard,
)
from integration_tests.test_strike_journeys import _StrikeField
from integration_tests.test_technique_effect_damage_journeys import (
    _DamageField,
    grant_damage_modifier,
)
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import Position
from world.areas.positioning.services import connect_positions, place_in_position
from world.checks.constants import ModifierLane, ModifierSize
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.modifier_models import ModifierValue
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import OpponentTier, StrikeDelivery, TargetingMode, TargetSelection
from world.combat.factories import (
    CombatOpponentFactory,
    CreatureTemplateFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatOpponent, CombatRoundAction, ThreatPoolEntry
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.services.boss.creature_spawn import spawn_from_creature_template
from world.combat.services.damage_level import npc_blow_damage, toughness_level
from world.combat.services.thing_damage import recoil_damage
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import (
    DamageTypeFactory,
)
from world.fatigue.constants import EffortLevel
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import EquippedItem
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima
from world.magic.models.modifier_level import CastPowerLevel
from world.skills.factories import MagicSkillFactory
from world.traits.factories import CharacterTraitValueFactory, SkillTraitFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue, Trait
from world.vitals.models import CharacterVitals
from world.vitals.services import get_vitals_consequence_config

DAGGER_DAMAGE = 8
DAGGER_LEVEL = 2
FIRE_PART = 4  # the number only marks the profile as authored damage; levels set the damage
ENCHANT_COST = 4
PULL_BONUS = 2
HARD_HITTER_POINTS = 30
HIGH_LEVEL = 4  # the level of the NPC whose blow meets a player's armor
ARMOR_LEVEL = 4


class _ThrowingField(_StrikeField):
    """Hobb with a throwable dagger in the Lane; an archer, weak to fire, in the Yard."""

    def setUp(self) -> None:
        super().setUp()
        strength = Trait.objects.get(name="strength")
        thrown_skill = SkillTraitFactory(name="Thrown Combat")
        self.thrown_check = CheckTypeFactory(name="Thrown Attack")
        CheckTypeTraitFactory(check_type=self.thrown_check, trait=strength, weight=1)
        CheckTypeTraitFactory(check_type=self.thrown_check, trait=thrown_skill, weight=1)
        CharacterTraitValueFactory(character=self.sheet, trait=thrown_skill, value=20)
        config = get_vitals_consequence_config()
        self.physical = DamageTypeFactory(name="Physical")
        config.physical_damage_type = self.physical
        config.save(update_fields=["physical_damage_type"])
        self.fire = DamageTypeFactory(name="Fire")

        lane = PositionFactory(room=self.steading, name="Lane")
        barn = PositionFactory(room=self.steading, name="Barn")
        yard = PositionFactory(room=self.steading, name="Yard")
        connect_positions(lane, barn)
        connect_positions(barn, yard)
        place_in_position(self.hobb, lane)
        self.archer = CombatOpponentFactory(
            encounter=self.encounter,
            name="Bandit archer",
            health=200,
            max_health=200,
        )
        place_in_position(self.archer.objectdb, yard)

        template = ItemTemplateFactory(
            name="Parrying dagger",
            weapon=True,
            gear_archetype=GearArchetype.MELEE_ONE_HAND,
            base_weapon_damage=DAGGER_DAMAGE,
            item_level=DAGGER_LEVEL,
            max_durability=20,
            can_be_thrown=True,
        )
        self.dagger = ItemInstanceFactory(template=template, durability=20)
        EquippedItem.objects.create(
            character=self.sheet,
            item_instance=self.dagger,
            body_region=BodyRegion.RIGHT_HAND,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.hobb.equipped_items.invalidate()

    def wreathe_the_blade(self, *, anima: int = 20):
        """Hobb knows the fire weapon technique and holds ``anima``."""
        CharacterAnimaFactory(character=self.sheet, current=anima, maximum=30)
        CastPowerLevel.objects.update_or_create(min_power=0, defaults={"level": 1})
        ModifierValue.objects.create(
            lane=ModifierLane.TO_HIT, level=1, size=ModifierSize.MODERATE, value=2
        )
        magic = CheckTypeFactory(name="Fire Magic Cast")
        CheckTypeTraitFactory(check_type=magic, trait=StatTraitFactory(name="Willpower"))
        fire_magic = MagicSkillFactory(name="Fire Magic")
        CharacterTraitValue.objects.create(character=self.sheet, trait=fire_magic, value=30)
        technique = TechniqueFactory(
            name="Wreathe the blade",
            skill=fire_magic,
            gift=GiftFactory(name="Ember"),
            anima_cost=ENCHANT_COST,
            intensity=1,
            control=1,
            strike_to_hit_size=ModifierSize.MODERATE,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=magic),
        )
        TechniqueDamageProfileFactory(
            technique=technique,
            damage_type=self.fire,
            minimum_success_level=1,
            uses_equipped_weapon=True,
        )
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        return technique

    def throw_at(self, opponent: CombatOpponent, *outcomes: str, **kwargs) -> int:
        """Throw the dagger at ``opponent`` and resolve; the health it lost."""
        result = self.web(
            self.hobb,
            "combat_strike",
            opponent_id=opponent.pk,
            weapon_id=self.dagger.pk,
            thrown=True,
            **kwargs,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        before = CombatOpponent.objects.get(pk=opponent.pk).health
        with self.forced_rolls(*outcomes):
            resolve_round(self.encounter)
        return before - CombatOpponent.objects.get(pk=opponent.pk).health

    def anima(self) -> int:
        return CharacterAnima.objects.get(character=self.sheet).current

    def damage_parts(self, damage_row: dict, lost: int) -> dict[str, int]:
        """The damage by type the damage row reports ("12 damage: 6 physical, 6 fire"), after
        checking that the parts add up to the ``lost`` health. A hit of one untyped part reads
        "8 damage" and has no parts to list: it comes back empty."""
        head, _, rest = damage_row["roll_breakdown"]["result"].partition(" damage: ")
        self.assertEqual(int(head.removesuffix(" damage")), lost)
        if not rest:
            return {}
        parts = {}
        for part in rest.split(", "):
            amount, word = part.split(" ", 1)
            parts[word] = int(amount)
        self.assertEqual(sum(parts.values()), lost)
        return parts


class ThrowingTheDagger(_ThrowingField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_the_dagger_is_offered_to_slash_and_to_throw(self) -> None:
        response = self.api(self.account_of(self.hobb)).get(f"/api/combat/{self.encounter.pk}/")
        own = next(
            p for p in response.json()["participants"] if p["character_sheet_id"] == self.sheet.pk
        )
        dagger_rows = [w for w in own["strike_weapons"] if w["item_instance_id"] == self.dagger.pk]
        self.assertEqual(
            [(w["strike_skill"], w["thrown"], w["damage_share"]) for w in dagger_rows],
            [("Melee Combat", False, None), ("Thrown Combat", True, 75)],
        )

    def test_a_throw_reaches_two_positions_for_its_share_and_stays_in_hand(self) -> None:
        refused = self.web(
            self.hobb, "combat_strike", opponent_id=self.archer.pk, weapon_id=self.dagger.pk
        )
        self.assertFalse(refused.detail.success)
        self.assertIn("out of reach", refused.detail.message)

        lost = self.throw_at(self.archer, "Success", "Success")

        self.assertGreater(lost, 0)
        self.assertTrue(
            EquippedItem.objects.filter(character=self.sheet, item_instance=self.dagger).exists()
        )
        hit_row, damage_row = self.shown_rolls()
        self.assertEqual(hit_row["roll_breakdown"]["lines"][0]["label"], "Thrown Combat")
        self.assertIn("thrown", damage_row["roll_breakdown"]["lines"][0]["label"])

    def test_a_weapon_that_cannot_be_thrown_is_refused_a_throw(self) -> None:
        sword = ItemInstanceFactory(
            template=ItemTemplateFactory(
                weapon=True, gear_archetype=GearArchetype.MELEE_ONE_HAND, base_weapon_damage=6
            )
        )
        EquippedItem.objects.create(
            character=self.sheet,
            item_instance=sword,
            body_region=BodyRegion.LEFT_HAND,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.hobb.equipped_items.invalidate()

        result = self.web(
            self.hobb, "combat_strike", opponent_id=self.archer.pk, weapon_id=sword.pk, thrown=True
        )

        self.assertFalse(result.detail.success)
        self.assertIn("not made for throwing", result.detail.message)

    def test_telnet_throws_and_enchants_with_words(self) -> None:
        self.wreathe_the_blade()
        self.connect_telnet(self.hobb)

        said = self.telnet(
            self.hobb, "strike/thrown Bandit archer with parrying dagger using wreathe the blade"
        )

        self.assertIn("You ready a throw at Bandit archer", said)
        self.assertIn("enchanted with Wreathe the blade", said)
        action = CombatRoundAction.objects.get(participant__character_sheet=self.sheet)
        self.assertTrue(action.strike_thrown)
        self.assertEqual(action.focused_action.name, "Wreathe the blade")
        with self.forced_rolls("Success", "Success", "Success"):
            resolve_round(self.encounter)
        self.assertTold(self.hobb, "The Parrying dagger is back in your hand.")
        self.assertTold(
            self.hobb, "You throw your Parrying dagger, enchanted with Wreathe the blade"
        )


class EnchantingTheStrike(_ThrowingField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_the_enchantment_adds_a_fire_part_to_the_throw_and_pays(self) -> None:
        technique = self.wreathe_the_blade()

        lost = self.throw_at(
            self.archer, "Success", "Success", "Success", technique_id=technique.pk
        )

        self.assertEqual(self.anima(), 20 - ENCHANT_COST)
        technique_row, hit_row, damage_row = self.shown_rolls()
        # The steel stays physical and the technique adds a fire part beside it.
        parts = self.damage_parts(damage_row, lost)
        self.assertEqual(sorted(parts), ["fire", "physical"])
        self.assertGreater(parts["physical"], 0)
        self.assertGreater(parts["fire"], 0)
        self.assertEqual(
            technique_row["roll_breakdown"]["heading"], "Technique roll: Wreathe the blade"
        )
        self.assertIn(
            {
                "label": "Anima",
                "value": str(ENCHANT_COST),
                "detail": "paid for this attack, hit or miss",
                "lapsed": False,
            },
            technique_row["roll_breakdown"]["lines"],
        )
        self.assertIn(
            {"label": "Fire Magic", "value": "30", "detail": "technique skill", "lapsed": False},
            technique_row["roll_breakdown"]["lines"],
        )
        # The fire part as the technique roll set it.
        self.assertEqual(
            technique_row["roll_breakdown"]["result"],
            f"Success: +2 to hit, {parts['fire']} fire",
        )
        self.assertIn(
            {
                "label": "Wreathe the blade, fire",
                "value": "",
                "detail": "technique part",
                "lapsed": False,
            },
            damage_row["roll_breakdown"]["lines"],
        )
        self.assertEqual(hit_row["roll_breakdown"]["lines"][0]["label"], "Thrown Combat")
        self.assertIn("Wreathe the blade", [line["label"] for line in hit_row["modifiers"]])

    @tag("regression")
    def test_a_bare_handed_enchanted_strike_does_not_list_a_part_of_nothing(self) -> None:
        """Regression for #5424. Bare hands have no size of their own, so beside the fire part
        the physical part takes no slice of the damage and deals 0. The line the player is told
        lists the parts that dealt damage: it never reads "0 physical" beside the fire."""
        technique = self.wreathe_the_blade()
        brawler = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit brawler", health=200, max_health=200
        )
        place_in_position(brawler.objectdb, Position.objects.get(room=self.steading, name="Lane"))

        result = self.web(
            self.hobb, "combat_strike", opponent_id=brawler.pk, technique_id=technique.pk
        )
        self.assertTrue(result.detail.success, result.detail.message)
        before = CombatOpponent.objects.get(pk=brawler.pk).health
        with self.forced_rolls("Success", "Success", "Success"):
            resolve_round(self.encounter)
        lost = before - CombatOpponent.objects.get(pk=brawler.pk).health

        self.assertGreater(lost, 0)
        told = self.shown_rolls()[-1]["roll_breakdown"]["result"]
        self.assertNotIn("0 physical", told)
        self.assertEqual(told, f"{lost} damage", "one part dealt damage, so nothing is split")

    def test_a_kind_wide_damage_modifier_counts_once_on_the_weapon_part(self) -> None:
        technique = self.wreathe_the_blade()
        before = self.damage_parts_of_a_throw(technique)
        grant_damage_modifier(self.sheet, "Any damage", 3)
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

        after = self.damage_parts_of_a_throw(technique)

        # The modifier reaches the steel through "Strike: base damage". The steel and the fire
        # share one damage level (#5424), so it lifts the level once and each part reads its
        # slice of the higher range: the fire part is no longer left as it was, and the whole
        # blow rises by one count of the modifier, not one for each part.
        self.assertGreater(sum(after.values()), sum(before.values()))
        self.assertGreaterEqual(after["physical"], before["physical"])
        self.assertGreaterEqual(after["fire"], before["fire"])

    def damage_parts_of_a_throw(self, technique) -> dict[str, int]:
        """An enchanted throw at the archer through a round; the damage by type it dealt."""
        shown = len(self.shown_rolls())
        lost = self.throw_at(
            self.archer, "Success", "Success", "Success", technique_id=technique.pk
        )
        return self.damage_parts(self.shown_rolls()[shown + 2], lost)

    def test_a_failed_technique_roll_still_pays_and_adds_nothing(self) -> None:
        technique = self.wreathe_the_blade()

        lost = self.throw_at(
            self.archer, "Failure", "Success", "Success", technique_id=technique.pk
        )

        self.assertEqual(self.anima(), 20 - ENCHANT_COST)
        technique_row, _hit_row, damage_row = self.shown_rolls()
        self.assertEqual(technique_row["roll_breakdown"]["result"], "Failure: nothing added")
        # Only the steel landed, as a plain throw: no fire part is listed beside it.
        self.assertGreater(lost, 0)
        self.assertEqual(self.damage_parts(damage_row, lost), {})

    def test_a_missed_enchanted_strike_still_pays(self) -> None:
        technique = self.wreathe_the_blade()

        lost = self.throw_at(self.archer, "Success", "Failure", technique_id=technique.pk)

        self.assertEqual(lost, 0)
        self.assertEqual(self.anima(), 20 - ENCHANT_COST)

    def test_too_little_anima_overspends_instead_of_refusing(self) -> None:
        technique = self.wreathe_the_blade(anima=2)

        lost = self.throw_at(
            self.archer,
            "Success",
            "Success",
            "Success",
            technique_id=technique.pk,
            confirm_soulfray_risk=True,
        )

        self.assertGreater(lost, 0)
        self.assertEqual(self.anima(), 0)


class APullReachesTheEnchantmentThroughItsThread(_ThrowingField):
    """A pull committed this round adds its roll bonus to the enchantment only when its
    thread relates to the technique cast into the Strike (#5067, slice 1 of #5066).

    The Strike takes no pull of its own: a pull reaches it from what else she declared
    that round, so the journey commits the round's pull at its service seam and reads the
    technique roll the turn panel shows.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def pull_on_a_thread_for(self, technique) -> None:
        from world.combat.models import CombatParticipant
        from world.combat.pull_helpers import commit_combat_pull
        from world.magic.constants import EffectKind, TargetKind
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
            ThreadFactory,
            ThreadPullCostFactory,
            ThreadPullEffectFactory,
        )
        from world.magic.services.magic_skills import resolve_cast_check
        from world.magic.types.pull import CastPullDeclaration

        resonance = ResonanceFactory()
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)
        ThreadPullEffectFactory(
            target_kind=TargetKind.TECHNIQUE,
            resonance=resonance,
            tier=1,
            effect_kind=EffectKind.FLAT_BONUS,
            flat_bonus_amount=PULL_BONUS,
        )
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=resonance, balance=5, lifetime_earned=5
        )
        thread = ThreadFactory(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=technique,
            level=10,
        )
        commit_combat_pull(
            CastPullDeclaration(tier=1, threads=(thread,)),
            CombatParticipant.objects.get(encounter=self.encounter, character_sheet=self.sheet),
            self.encounter,
            technique_id=technique.pk,
            cast_check=resolve_cast_check(self.hobb, technique),
        )

    def pull_lines(self) -> list[str]:
        technique_row = self.shown_rolls()[0]
        self.assertEqual(
            technique_row["roll_breakdown"]["heading"], "Technique roll: Wreathe the blade"
        )
        return [
            line["label"] for line in technique_row["modifiers"] if line["label"] == "Combat pull"
        ]

    def test_a_pull_on_the_enchanting_technique_adds_to_its_roll(self) -> None:
        technique = self.wreathe_the_blade()
        self.pull_on_a_thread_for(technique)

        self.throw_at(self.archer, "Success", "Success", "Success", technique_id=technique.pk)

        self.assertEqual(self.pull_lines(), ["Combat pull"])

    def test_a_pull_on_another_technique_adds_nothing(self) -> None:
        technique = self.wreathe_the_blade()
        other = TechniqueFactory(name="Quench", gift=GiftFactory(name="Tide"))
        CharacterTechniqueFactory(character=self.sheet, technique=other)
        self.pull_on_a_thread_for(other)

        self.throw_at(self.archer, "Success", "Success", "Success", technique_id=technique.pk)

        self.assertEqual(self.pull_lines(), [])


class AKnifeStyleCountsOnAThrow(_ThrowingField):
    """A style that lists one-handed melee fits the dagger thrown too (owner ruling)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_the_style_skill_counts_on_the_throw(self) -> None:
        style = _style(GearArchetype.MELEE_ONE_HAND)
        CharacterTraitValue.objects.create(character=self.sheet, trait=style.skill, value=20)
        _give_style(self.sheet, style)

        self.throw_at(self.archer, "Success", "Success")

        hit_row = self.shown_rolls()[0]
        self.assertIn(
            {"label": STYLE, "value": "20", "detail": "style skill", "lapsed": False},
            hit_row["roll_breakdown"]["lines"],
        )


class FireOnNPCsBeyondTheStrike(_DamageField):
    """A player's fire technique (not a weapon technique) through the round: a boss and a
    hero-killer are harder to hurt than an ordinary bandit, a boss until its break window
    opens (#5424: the tier is part of the opponent's toughness)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.designate_physical()
        self.bolt = self.technique(self.ember, (6, self.fire))
        # Strong enough that the tiers' toughness shows in what lands: a weak hit is mitigated
        # to the same few points whatever it meets.
        grant_damage_modifier(self.sheet, "Any damage", HARD_HITTER_POINTS)

    def test_a_boss_takes_less_than_an_ordinary_opponent_until_its_window_opens(self) -> None:
        ordinary = self.strike(self.bolt)
        self.bandit.tier = OpponentTier.BOSS
        self.bandit.save(update_fields=["tier"])

        walled = self.strike(self.bolt)

        self.assertGreater(ordinary, 0)
        self.assertGreater(walled, 0)
        self.assertLess(walled, ordinary)
        self.bandit.vulnerability_rounds_remaining = 2
        self.bandit.save(update_fields=["vulnerability_rounds_remaining"])
        self.assertGreater(self.strike(self.bolt), walled)

    def test_a_hero_killer_takes_less_than_a_boss(self) -> None:
        self.bandit.tier = OpponentTier.BOSS
        self.bandit.save(update_fields=["tier"])
        boss = self.strike(self.bolt)
        self.bandit.tier = OpponentTier.HERO_KILLER
        self.bandit.save(update_fields=["tier"])

        hero_killer = self.strike(self.bolt)

        self.assertGreater(hero_killer, 0)
        self.assertLess(hero_killer, boss)


class AWeaponTechniqueIsCastOnlyIntoAStrike(_DamageField):
    """Declared on its own in the focused slot, a weapon technique is refused (#5026)."""

    def test_the_focused_slot_refuses_it(self) -> None:
        technique = self.technique(self.ember, (4, self.fire))
        profile = technique.damage_profiles.get()
        profile.uses_equipped_weapon = True
        profile.save(update_fields=["uses_equipped_weapon"])
        technique.__dict__.pop("cached_damage_profiles", None)
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )

        with self.assertRaises(ActionDispatchError) as raised:
            dispatch_player_action(
                self.hobb,
                ref,
                {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": self.bandit.pk},
            )

        self.assertEqual(raised.exception.code, ActionDispatchError.CAST_INTO_STRIKE)
        self.assertFalse(CombatRoundAction.objects.filter(participant__encounter=self.encounter))


class ArmorOnAPlayer(_TheYard):
    """Mira in a jerkin, struck by an NPC's blow through a real round; her defence roll is held
    at a plain failure, so the whole blow arrives. Armor with a level of its own is part of her
    toughness (#5424), so what lands is the blow's worth against that toughness."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        config = get_vitals_consequence_config()
        self.physical = DamageTypeFactory(name="Physical")
        config.physical_damage_type = self.physical
        config.save(update_fields=["physical_damage_type"])

    def npc_blow(self) -> tuple[CombatOpponent, ThreatPoolEntry]:
        """A blade-wielder joins the fight; its opponent and its entry."""
        pool = ThreatPoolFactory(name="Physical attacks")
        entry = ThreatPoolEntryFactory(
            pool=pool,
            name="Physical bolt",
            damage_type=self.physical,
            delivery=StrikeDelivery.MELEE,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
            defense_check_type=self.defense,
        )
        template = CreatureTemplateFactory(
            name="Physical caster", tier=OpponentTier.MOOK, threat_pool=pool, speed_hops=0
        )
        opponent = spawn_from_creature_template(self.encounter, template)
        opponent.level = HIGH_LEVEL
        opponent.save(update_fields=["level"])
        return opponent, entry

    def jerkin_of(self, character):
        return EquippedItem.objects.get(character=character.sheet_data).item_instance.template

    def test_armor_with_a_level_lowers_the_blow_that_lands(self) -> None:
        mira = self.fighter("Mira")
        opponent, entry = self.npc_blow()
        unarmored = npc_blow_damage(opponent, entry, mira.sheet_data)
        template = self.jerkin_of(mira)
        template.item_level = ARMOR_LEVEL
        template.save(update_fields=["item_level"])
        mira.equipped_items.invalidate()
        armored = npc_blow_damage(opponent, entry, mira.sheet_data)

        self.resolve(RollsInTurn({"Mira": [0]}))

        self.assertLess(armored, unarmored)
        self.assertEqual(self.health(mira), HEALTH - armored)


class StrikingSomeoneToughCostsTheStriker(_ThrowingField):
    """Recoil reaches strikes at people (#5350, owner ruling 2026-12-16): a mundane blow at an
    opponent tougher than the striker costs her as a blow at a wall does, a bare hand health
    and a weapon wear; a strike made with a technique costs nothing."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        lane = Position.objects.get(room=self.steading, name="Lane")
        self.brute = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit brute", level=3, health=500, max_health=500
        )
        place_in_position(self.brute.objectdb, lane)
        self.runt = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit runt", level=1, health=500, max_health=500
        )
        place_in_position(self.runt.objectdb, lane)

    def hobb_health(self) -> int:
        return CharacterVitals.objects.get(character_sheet=self.sheet).health

    def strike_resolved(self, opponent: CombatOpponent, *outcomes: str, **kwargs) -> None:
        result = self.web(self.hobb, "combat_strike", opponent_id=opponent.pk, **kwargs)
        self.assertTrue(result.detail.success, result.detail.message)
        with self.forced_rolls(*outcomes):
            resolve_round(self.encounter)

    def toughness_of(self, target) -> object:
        return toughness_level(target, damage_type=self.physical, encounter=self.encounter)

    def test_a_bare_hand_at_a_tougher_opponent_hurts_the_striker(self) -> None:
        own = toughness_level(self.sheet, damage_type=None)
        brute = self.toughness_of(CombatOpponent.objects.get(pk=self.brute.pk))
        self.assertGreater(brute, own)
        self.connect_telnet(self.hobb)

        self.telnet(self.hobb, "strike Bandit brute")
        with self.forced_rolls("Success", "Success"):
            resolve_round(self.encounter)

        # The recoil is damage like any other, so her own toughness softens it a little.
        lost = 100 - self.hobb_health()
        self.assertGreater(lost, 0)
        self.assertLessEqual(lost, recoil_damage(striking_toughness=own, struck_toughness=brute))
        self.assertTold(self.hobb, "The blow hurts you.")

    def test_a_bare_hand_at_a_weaker_opponent_costs_nothing(self) -> None:
        CharacterClassLevelFactory(character=self.sheet, level=10)
        self.sheet.invalidate_class_level_cache()
        self.assertLess(
            self.toughness_of(CombatOpponent.objects.get(pk=self.runt.pk)),
            self.toughness_of(self.sheet),
        )

        self.strike_resolved(self.runt, "Success", "Success")

        self.assertEqual(self.hobb_health(), 100)

    def test_a_missed_strike_costs_nothing(self) -> None:
        self.strike_resolved(self.brute, "Failure")

        self.assertEqual(self.hobb_health(), 100)

    def test_a_weapon_takes_the_recoil_as_wear_and_the_striker_is_unhurt(self) -> None:
        before = self.dagger.durability
        brute = self.toughness_of(CombatOpponent.objects.get(pk=self.brute.pk))

        self.strike_resolved(self.brute, "Success", "Success", weapon_id=self.dagger.pk)

        self.dagger.refresh_from_db()
        wear = recoil_damage(striking_toughness=Decimal(DAGGER_LEVEL), struck_toughness=brute)
        self.assertGreater(wear, 0)
        # The blow's own wear of one, then the recoil.
        self.assertEqual(self.dagger.durability, before - 1 - wear)
        self.assertEqual(self.hobb_health(), 100)

    def test_a_strike_with_a_technique_costs_nothing(self) -> None:
        technique = self.wreathe_the_blade()

        self.strike_resolved(self.brute, "Success", "Success", "Success", technique_id=technique.pk)

        self.assertEqual(self.anima(), 20 - ENCHANT_COST, "the technique was cast")
        self.assertEqual(self.hobb_health(), 100)
