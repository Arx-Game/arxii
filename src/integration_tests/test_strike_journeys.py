"""Journeys for the basic Strike (#4858, slice 1 of #4844).

Hobb has no techniques. In a fight at the Steading he Strikes a bandit through the web
dispatch (``combat_strike``) and through telnet, with his equipped sword or his bare hands.
The round resolves with each roll forced to the outcome a test names; what is read back is
the bandit's lost health, the two roll records the turn panel shows (hit roll, then damage
roll, each laid out as rows) through the consequence-outcomes REST endpoint, what each
character was told, and Hobb's engagement intensity.

The attack checks are composed like production's: "Melee Attack" is strength x1 + the Melee
Combat skill x1, "Unarmed Attack" strength + Unarmed Combat. Expected values come from the
spec and the catalog defaults, not from the code: a landed Strike deals the weapon's damage
times the damage multiplier for the damage roll (Success is x1 here), never below the
Strike's base damage of 3; bare hands deal 2; a vow scaling "Strike: base damage" by +1 a
level at thread level 3 adds 3; a miss adds 1 intensity, and each point of intensity adds 1
to the next hit roll. A Success hit is "fair", a Critical Success "good".
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CombatRoundActionFactory,
)
from world.combat.models import CombatOpponent, CombatRoundAction
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_mounted_combat import _equip_weapon
from world.covenants.constants import CovenantType
from world.covenants.factories import CovenantFactory, CovenantRoleFactory, engage_vow_with_thread
from world.covenants.models import VowStatScaling
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import EquippedItem, ItemInstance
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, ManeuverEffectKey
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import ModifierTargetFactory
from world.mechanics.maneuver_effects import ensure_maneuver_effects, get_maneuver_effect
from world.mechanics.models import ModifierCategory
from world.scenes.constants import RoundStatus
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckSystemSetupFactory,
    SkillTraitFactory,
    StatTraitFactory,
)
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The level the weapons here count at (a weapon template with no level adds nothing to damage).
WEAPON_LEVEL = 1


class _StrikeField(JourneyCase):
    """Hobb, unskilled in magic, facing a bandit at the Steading."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ensure_maneuver_effects()
        # Composed like production's attack checks: strength x1 + the strike skill x1.
        strength = StatTraitFactory(name="strength")
        StatTraitFactory(name="agility")
        melee_skill = SkillTraitFactory(name="Melee Combat")
        unarmed_skill = SkillTraitFactory(name="Unarmed Combat")
        self.melee = CheckTypeFactory(name="Melee Attack")
        CheckTypeTraitFactory(check_type=self.melee, trait=strength, weight=1)
        CheckTypeTraitFactory(check_type=self.melee, trait=melee_skill, weight=1)
        self.unarmed = CheckTypeFactory(name="Unarmed Attack")
        CheckTypeTraitFactory(check_type=self.unarmed, trait=strength, weight=1)
        CheckTypeTraitFactory(check_type=self.unarmed, trait=unarmed_skill, weight=1)

        self.steading = self.make_room("The Steading")
        self.hobb = self.make_player("Hobb", room=self.steading)
        self.sheet = self.hobb.sheet_data
        self.melee_rating = CharacterTraitValueFactory(
            character=self.sheet, trait=melee_skill, value=25
        )
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS, round_number=0, room=self.steading
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.bandit = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit", health=200, max_health=200
        )
        # Opening the round gives Hobb his combat engagement, as a real fight does.
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    def equip_sword(self):
        return self.equip_leveled(GearArchetype.MELEE_ONE_HAND)

    def equip_leveled(self, archetype: str):
        """A weapon of ``archetype`` in Hobb's hand, with a level of its own so it adds damage."""
        weapon = _equip_weapon(self.hobb, archetype=archetype, damage=6)
        weapon.template.item_level = WEAPON_LEVEL
        weapon.template.save(update_fields=["item_level"])
        return weapon

    def next_round(self) -> None:
        """Open the next declaration phase, as the fight goes on."""
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    @contextmanager
    def forced_rolls(self, *outcome_names: str) -> Iterator[list[dict[str, Any]]]:
        """Each strike roll lands at the next named outcome; the list gets each roll's
        check type and the modifiers it was rolled with (hit roll, then the impact roll
        against the bandit's toughness, which a missed hit never makes)."""
        outcomes = [CheckOutcome.objects.get(name=name) for name in outcome_names]
        rolled: list[dict[str, Any]] = []

        def forced(character, check_type, *args, **kwargs):
            rolled.append({"check_type": check_type, **kwargs})
            outcome = outcomes[min(len(rolled), len(outcomes)) - 1]
            with force_check_outcome(outcome):
                return perform_check(character, check_type, *args, **kwargs)

        # The hit roll goes through the combat services' name; the impact roll through the
        # check services' own.
        with (
            patch("world.combat.services.perform_check", side_effect=forced),
            patch("world.checks.services.perform_check", side_effect=forced),
        ):
            yield rolled

    def strike(self, **kwargs: Any):
        return self.web(self.hobb, "combat_strike", opponent_id=self.bandit.pk, **kwargs)

    def strike_and_resolve(self, *outcome_names: str, **kwargs: Any) -> tuple[int, list[dict]]:
        """Declare the Strike, resolve the round; return (damage dealt, the rolls)."""
        result = self.strike(**kwargs)
        self.assertTrue(result.detail.success, result.detail.message)
        before = CombatOpponent.objects.get(pk=self.bandit.pk).health
        with self.forced_rolls(*outcome_names) as rolled:
            resolve_round(self.encounter)
        after = CombatOpponent.objects.get(pk=self.bandit.pk).health
        return before - after, rolled

    def shown_rolls(self) -> list[dict[str, Any]]:
        """The roll records the turn panel reads for Hobb in this fight, oldest first."""
        response = self.api(self.account_of(self.hobb)).get(
            "/api/checks/consequence-outcomes/",
            {"character": self.sheet.pk, "encounter": self.encounter.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        return list(reversed(response.json()["results"]))

    def intensity(self) -> int:
        return CharacterEngagement.objects.get(character=self.sheet).intensity_modifier


class StrikeWithAWeapon(_StrikeField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_a_landed_strike_rolls_to_hit_then_for_damage(self) -> None:
        sword = self.equip_sword()

        damage, rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        self.assertGreater(damage, 0)
        self.assertEqual([roll["check_type"] for roll in rolled], [self.melee, self.melee])
        # The hit roll is opposed by the bandit's defense; the damage roll, by its toughness.
        self.assertGreater(rolled[1]["target_difficulty"], 0)
        self.assertEqual(rolled[0]["stat_override"], "agility")
        hit_row, damage_row = self.shown_rolls()
        self.assertEqual(
            hit_row["roll_breakdown"],
            {
                "heading": "Hit roll against Bandit's defense",
                "lines": [
                    {
                        "label": "Melee Combat",
                        "value": "25",
                        "detail": "strike skill for one-handed melee",
                        "lapsed": False,
                    },
                    {
                        "label": "Agility",
                        "value": "",
                        "detail": "stat for one-handed melee",
                        "lapsed": False,
                    },
                ],
                "result": "Hit, fair",
                "result_note": "then the damage roll",
            },
        )
        self.assertEqual(
            damage_row["roll_breakdown"],
            {
                "heading": "Damage roll",
                "lines": [
                    {
                        "label": sword.display_name,
                        "value": "",
                        "detail": "weapon damage and quality",
                        "lapsed": False,
                    },
                    {
                        "label": "Melee Combat",
                        "value": "25",
                        "detail": "strike skill",
                        "lapsed": False,
                    },
                ],
                "result": f"{damage} damage",
                "result_note": "",
            },
        )

    def test_the_breakdown_shows_the_rating_that_was_rolled(self) -> None:
        sword = self.equip_sword()
        self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        # Hobb trains Melee Combat after the fight; the record still shows the 25 he rolled.
        self.melee_rating.value = 40
        self.melee_rating.save()

        hit_row, damage_row = self.shown_rolls()
        self.assertEqual(hit_row["roll_breakdown"]["lines"][0]["value"], "25")
        self.assertEqual(damage_row["roll_breakdown"]["lines"][1]["value"], "25")

    def test_a_great_hit_reads_good(self) -> None:
        sword = self.equip_sword()

        self.strike_and_resolve("Critical Success", "Success", weapon_id=sword.pk)

        self.assertEqual(self.shown_rolls()[0]["roll_breakdown"]["result"], "Hit, good")

    def test_a_better_damage_roll_deals_more(self) -> None:
        sword = self.equip_sword()

        poor, _rolled = self.strike_and_resolve("Success", "Failure", weapon_id=sword.pk)
        self.next_round()
        good, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)
        self.next_round()
        great, _rolled = self.strike_and_resolve("Success", "Critical Success", weapon_id=sword.pk)

        self.assertGreater(poor, 0, "a poor damage roll after a landed hit still hurts")
        self.assertLess(poor, good)
        self.assertLess(good, great)

    def test_the_room_reads_the_strike(self) -> None:
        sword = self.equip_sword()
        self.watch(self.hobb)

        self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        self.assertShownRow(self.hobb, "Hobb strikes Bandit with an Item Template")

    def test_the_turn_panel_offers_each_equipped_weapon_and_bare_hands(self) -> None:
        sword = self.equip_sword()

        response = self.api(self.account_of(self.hobb)).get(f"/api/combat/{self.encounter.pk}/")

        self.assertEqual(response.status_code, 200, response.content)
        own = next(
            p for p in response.json()["participants"] if p["character_sheet_id"] == self.sheet.pk
        )
        self.assertEqual(
            own["strike_weapons"],
            [
                {
                    "item_instance_id": sword.pk,
                    "name": sword.display_name,
                    "gear_kind": "One-Handed Melee",
                    "strike_skill": "Melee Combat",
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

    def test_the_weapon_choices_keep_their_order_after_a_strike_wears_one(self) -> None:
        sword = self.equip_sword()
        knives = ItemInstanceFactory(
            template=ItemTemplateFactory(
                weapon=True, gear_archetype=GearArchetype.THROWN, base_weapon_damage=3
            ),
            durability=10,
        )
        EquippedItem.objects.create(
            character=self.sheet,
            item_instance=knives,
            body_region=BodyRegion.LEFT_HAND,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.hobb.equipped_items.invalidate()

        def offered() -> list[int | None]:
            response = self.api(self.account_of(self.hobb)).get(f"/api/combat/{self.encounter.pk}/")
            own = next(
                p
                for p in response.json()["participants"]
                if p["character_sheet_id"] == self.sheet.pk
            )
            return [w["item_instance_id"] for w in own["strike_weapons"]]

        self.assertEqual(offered(), [sword.pk, knives.pk, None])

        self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)
        self.hobb.equipped_items.invalidate()

        self.assertLess(ItemInstance.objects.get(pk=sword.pk).durability, 10)
        self.assertEqual(offered(), [sword.pk, knives.pk, None])

    def test_a_weapon_not_equipped_is_refused(self) -> None:
        result = self.strike(weapon_id=999_999)

        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, "You have no such weapon equipped.")
        self.assertFalse(CombatRoundAction.objects.filter(participant__encounter=self.encounter))

    def test_a_vow_on_strike_base_damage_adds_to_every_landed_strike(self) -> None:
        sword = self.equip_sword()
        without_the_vow, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)
        self.next_round()
        category = ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME)
        target = ModifierTargetFactory(
            category=category,
            name="Strike damage vow",
            scope_maneuver_effect=get_maneuver_effect(ManeuverEffectKey.STRIKE_BASE_DAMAGE),
        )
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        engage_vow_with_thread(
            self.sheet,
            role,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=30,
        )
        VowStatScaling.objects.create(covenant_role=role, modifier_target=target, bonus_per_level=1)

        damage, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        self.assertGreater(damage, without_the_vow)


class StrikeBareHanded(_StrikeField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_bare_hands_hit_for_the_bare_hands_damage(self) -> None:
        damage, rolled = self.strike_and_resolve("Success", "Success")

        self.assertGreater(damage, 0)
        self.assertEqual(rolled[0]["check_type"], self.unarmed)
        hit_row, damage_row = self.shown_rolls()
        self.assertEqual(
            [line["label"] for line in hit_row["roll_breakdown"]["lines"]],
            ["Unarmed Combat", "Strength"],
        )
        self.assertEqual(damage_row["roll_breakdown"]["lines"][0]["label"], "Bare hands")
        self.assertEqual(damage_row["roll_breakdown"]["result"], f"{damage} damage")

    def test_a_check_with_no_skill_shows_only_its_stats(self) -> None:
        # Production's Ranged Attack is agility + perception and weights no skill.
        self.unarmed.traits.filter(trait__trait_type="skill").delete()

        self.strike_and_resolve("Success", "Success")

        hit_row, damage_row = self.shown_rolls()
        self.assertEqual(
            [line["label"] for line in hit_row["roll_breakdown"]["lines"]], ["Strength"]
        )
        self.assertEqual(
            [line["label"] for line in damage_row["roll_breakdown"]["lines"]], ["Bare hands"]
        )

    def test_a_strike_with_no_strike_skill_set_up_is_refused(self) -> None:
        self.unarmed.delete()

        result = self.strike()

        self.assertFalse(result.detail.success)
        self.assertEqual(
            result.detail.message,
            "Cannot strike with bare hands: Unarmed Attack is not set up yet.",
        )


class MissesBuildIntensity(_StrikeField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_a_miss_raises_intensity_and_it_adds_to_the_next_hit_roll(self) -> None:
        sword = self.equip_sword()
        self.assertEqual(self.intensity(), 0)

        damage, rolled = self.strike_and_resolve("Failure", weapon_id=sword.pk)

        self.assertEqual(damage, 0)
        self.assertEqual(len(rolled), 1)  # no damage roll after a miss
        self.assertEqual(self.intensity(), 1)
        missed_with = rolled[0]["extra_modifiers"]

        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()
        _damage, rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        self.assertEqual(rolled[0]["extra_modifiers"], missed_with + 1)
        latest_hit = self.shown_rolls()[-2]
        self.assertIn("Intensity", [line["label"] for line in latest_hit["modifiers"]])
        first_hit = self.shown_rolls()[0]["roll_breakdown"]
        self.assertEqual(first_hit["result"], "Miss")
        self.assertEqual(first_hit["result_note"], "")

    def test_intensity_helps_attacks_only_never_a_heal_or_ward(self) -> None:
        from world.combat.models import CombatParticipant
        from world.combat.services.techniques.intensity import intensity_to_hit_contribution

        sword = self.equip_sword()
        self.strike_and_resolve("Failure", weapon_id=sword.pk)
        self.assertEqual(self.intensity(), 1)
        hobb = CombatParticipant.objects.get(encounter=self.encounter, character_sheet=self.sheet)
        round_number = self.encounter.round_number + 1

        at_the_bandit = CombatRoundActionFactory.build(
            participant=hobb, round_number=round_number, focused_opponent_target=self.bandit
        )
        at_an_ally = CombatRoundActionFactory.build(
            participant=hobb, round_number=round_number, focused_ally_target=hobb
        )
        at_nobody = CombatRoundActionFactory.build(participant=hobb, round_number=round_number)

        attack = intensity_to_hit_contribution(hobb, at_the_bandit)
        self.assertIsNotNone(attack)
        self.assertEqual((attack.source_label, attack.value), ("Intensity", 1))
        self.assertIsNone(intensity_to_hit_contribution(hobb, at_an_ally))
        self.assertIsNone(intensity_to_hit_contribution(hobb, at_nobody))


class StrikeThroughTelnet(_StrikeField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_strike_with_a_named_weapon(self) -> None:
        sword = self.equip_sword()

        told = self.telnet(self.hobb, f"strike bandit with {sword.display_name}")

        self.assertIn(f"You ready a strike at Bandit with your {sword.display_name}.", told)
        before = CombatOpponent.objects.get(pk=self.bandit.pk).health
        with self.forced_rolls("Success", "Success"):
            resolve_round(self.encounter)
        self.assertGreater(before - CombatOpponent.objects.get(pk=self.bandit.pk).health, 0)

    def test_the_striker_is_told_in_the_second_person_and_the_room_in_the_third(self) -> None:
        sword = self.equip_sword()
        wren = self.make_player("Wren", room=self.steading)
        self.connect_telnet(self.hobb)
        self.connect_telnet(wren)
        self.watch(wren)
        self.telnet(self.hobb, f"strike bandit with {sword.display_name}")

        with (
            self.captureOnCommitCallbacks(execute=True),
            self.forced_rolls("Critical Success", "Success"),
        ):
            resolve_round(self.encounter)

        name = sword.display_name
        dealt = 200 - CombatOpponent.objects.get(pk=self.bandit.pk).health
        self.assertGreater(dealt, 0)
        self.assertTold(
            self.hobb, f"You strike Bandit with your {name}. A good hit: {dealt} damage."
        )
        self.assertNotTold(self.hobb, "Hobb strikes Bandit")
        self.assertTold(wren, f"Hobb strikes Bandit with an {name}. A good hit: {dealt} damage.")

    def test_a_roomless_fight_tells_the_striker_nothing_like_the_room(self) -> None:
        # A technique outcome in an encounter with no room reaches no one; a Strike's
        # own second-person line follows the same rule.
        sword = self.equip_sword()
        self.encounter.room = None
        self.encounter.save(update_fields=["room"])
        self.connect_telnet(self.hobb)

        self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        self.assertNotTold(self.hobb, "You strike Bandit")
        self.assertNotTold(self.hobb, "Hobb strikes Bandit")

    def test_the_strikers_line_comes_before_the_aftermath(self) -> None:
        sword = self.equip_sword()
        self.bandit.health = 3
        self.bandit.save(update_fields=["health"])
        self.connect_telnet(self.hobb)
        self.telnet(self.hobb, f"strike bandit with {sword.display_name}")

        with self.captureOnCommitCallbacks(execute=True), self.forced_rolls("Success", "Success"):
            resolve_round(self.encounter)

        told = self.said(self.hobb)
        self.assertIn("You strike Bandit", told)
        self.assertIn("Aftermath:", told)
        self.assertLess(told.index("You strike Bandit"), told.index("Aftermath:"))

    def test_combat_strike_with_no_weapon_is_bare_handed(self) -> None:
        told = self.telnet(self.hobb, "combat strike bandit")

        self.assertIn("You ready a strike at Bandit with your bare hands.", told)
        before = CombatOpponent.objects.get(pk=self.bandit.pk).health
        with self.forced_rolls("Success", "Success"):
            resolve_round(self.encounter)
        self.assertGreater(before - CombatOpponent.objects.get(pk=self.bandit.pk).health, 0)

    def test_a_weapon_you_do_not_carry_is_refused(self) -> None:
        told = self.telnet(self.hobb, "strike bandit with halberd")

        self.assertIn("You have no such weapon equipped.", told)


class StrikeRecordsWhatWasRolled(_StrikeField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_a_renamed_weapon_does_not_rewrite_the_damage_row(self) -> None:
        sword = self.equip_sword()
        shown = sword.display_name
        self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)

        sword.custom_name = "Rusty Shard"
        sword.save()

        _hit, damage_row = self.shown_rolls()
        self.assertEqual(damage_row["roll_breakdown"]["lines"][0]["label"], shown)

    def test_another_player_in_the_scene_sees_no_breakdown(self) -> None:
        from world.scenes.factories import SceneParticipationFactory

        sword = self.equip_sword()
        damage, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)
        wren = self.make_player("Wren", room=self.steading)
        SceneParticipationFactory(scene=self.encounter.scene, account=self.account_of(wren))

        # A reader who does not play the character cannot list rows by character id, so Wren
        # reads the fight's rows by the encounter alone.
        response = self.api(self.account_of(wren)).get(
            "/api/checks/consequence-outcomes/", {"encounter": self.encounter.pk}
        )

        self.assertEqual(response.status_code, 200, response.content)
        rows = response.json()["results"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["roll_breakdown"] is None for row in rows))
        # Nor the numbers behind his rolls (#4884); the result line stays, as the room
        # heard it.
        self.assertTrue(all(row["modifiers"] == [] for row in rows))
        self.assertEqual([row["summary"] for row in rows], [f"{damage} damage", "Hit, fair"])
        # Hobb's own account still sees his rows laid out.
        self.assertTrue(all(row["roll_breakdown"] for row in self.shown_rolls()))


class StrikeWithUnarmedGear(_StrikeField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_equipped_wraps_are_offered_and_their_damage_is_used(self) -> None:
        wraps = self.equip_leveled(GearArchetype.UNARMED)

        response = self.api(self.account_of(self.hobb)).get(f"/api/combat/{self.encounter.pk}/")
        own = next(
            p for p in response.json()["participants"] if p["character_sheet_id"] == self.sheet.pk
        )
        self.assertEqual([w["item_instance_id"] for w in own["strike_weapons"]], [wraps.pk, None])

        with_wraps, rolled = self.strike_and_resolve("Success", "Success", weapon_id=wraps.pk)
        self.next_round()
        bare, _rolled = self.strike_and_resolve("Success", "Success")

        self.assertGreater(bare, 0)
        self.assertGreater(with_wraps, bare, "the wraps add their own damage to the fists")
        self.assertEqual(rolled[0]["check_type"], self.unarmed)

    def test_bare_hands_still_deal_the_catalog_value_beside_wraps(self) -> None:
        bare, _rolled = self.strike_and_resolve("Success", "Success")
        self.next_round()
        self.equip_leveled(GearArchetype.UNARMED)

        bare_beside_wraps, _rolled = self.strike_and_resolve("Success", "Success")

        self.assertEqual(bare_beside_wraps, bare, "wraps worn but not chosen add nothing")


class MissSurgesStayQuiet(_StrikeField):
    def beats_for(self, character) -> list[dict]:
        response = self.api(self.account_of(character)).get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["surge_beats"]

    def test_a_miss_surge_shows_to_its_owner_only_and_says_nothing(self) -> None:
        from world.combat.factories import EscalationCurveFactory
        from world.scenes.factories import SceneParticipationFactory

        self.encounter.escalation_curve = EscalationCurveFactory()
        self.encounter.save(update_fields=["escalation_curve"])
        sword = self.equip_sword()
        wren = self.make_player("Wren", room=self.steading)
        SceneParticipationFactory(scene=self.encounter.scene, account=self.account_of(wren))

        self.strike_and_resolve("Failure", weapon_id=sword.pk)

        own = [b for b in self.beats_for(self.hobb) if b.get("trigger_kind") == "missed"]
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0]["narration"], "")
        self.assertEqual(self.beats_for(wren), [])
