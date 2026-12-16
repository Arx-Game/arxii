"""Journeys for a technique damage modifier that grows with its target's soak (#4892).

The owner's ruling on #4824: the target's soak input works only on technique damage, Charge
included, read against the opponent being hit at the damage step. Hobb holds "Plate-breaker",
"+1 damage per 5 of the target's soak, at most +6". An opponent's soak no longer takes health
off a hit (#5424) as a flat subtraction: it counts as a share of a level of the opponent's
toughness, so a soaked opponent loses less to the same blow, with the row or without it. The
soak also feeds this input, and the points the input adds raise the damage level of the hit.

Every roll lands at Success and the impact roll puts the hit in the middle of its damage range,
so the same blow deals the same damage every time. The expected values are relations between
blows, not numbers read from the code. Each blow is compared with the same blow on the same
opponent before Hobb held the row, because the opponent's soak also raises its toughness:

* A strike on a bandit with soak 20 deals more with the row than without it, and the row's
  input there is four steps, +4 (one per 5 of soak). Against soak 80 (sixteen steps) the row's
  input is held at the cap, +6, which is what it is against soak 30 (exactly six steps), and
  the strike still deals more than it does without the row. Against soak 0 there is no step
  and the strike deals what it deals with no row.
* One area sweep on a soak 20 bandit and a soak 0 archer of the same level: the row adds to the
  bandit's loss and leaves the archer's loss as it was.
* A bandit with soak 20 that is vulnerable soaks nothing, so the input reads 0: the strike deals
  what it deals to the same vulnerable bandit with soak 0.
* A condition on Hobb carrying the same input adds to the strike the same way.
* Hobb's Charge with the row on Charge damage deals more against soak 20 than without the row.
* In a duel, Vex's mirror reads her worn armor's soak 10 (+6 at one point per point): the
  strike deals more than the same strike before Hobb held the row.
* A swarm has no soak, even with a ``soak_value`` authored on it: a strike with the row
  clears as many bodies from a swarm with soak 20 authored as from one with soak 0.
* The same row that adds points on a strike reads 0 away from the damage step (the modifier
  breakdown on its own).
* The basic Strike reads it too (owner ruling on #4892): a sword Strike on a soak 10 bandit with
  the row on any damage, or on "Strike: base damage", deals more than the same Strike with no
  row. Bare hands with "+1 per point of the target's soak, at most +6" on "Strike: bare hands
  damage" against soak 4 deal more than bare hands with no row.
* Staff can give the input to technique damage and Charge damage, and cannot give it to a to-hit
  target or a check target.

Every technique blow here is untyped (Physical), the type soak stands against: an ordinary
opponent's soak stops Physical only (#5026).

The outcome checked is the health (or bodies) the opponent lost. The web dispatch path tells
Hobb no text line in this harness, so there is no narration to pin here.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse

from actions.constants import ActionBackend, ActionTargetType
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.test_facet_effect_bonus_journeys import _WolfFangField
from integration_tests.test_strike_journeys import _StrikeField
from integration_tests.test_technique_effect_damage_journeys import _DamageField
from world.areas.positioning.services import place_in_position
from world.checks.constants import ModifierSize
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.duels import create_pvp_duel
from world.combat.factories import CombatOpponentFactory, SwarmOpponentFactory
from world.combat.models import CombatOpponent, CombatParticipant
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionModifierEffect
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.models import DistinctionEffect
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.fatigue.constants import EffortLevel
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.magic.models import TechniqueDamageProfile
from world.mechanics.constants import (
    MANEUVER_EFFECT_CATEGORY_NAME,
    AmountInput,
    EffectKind,
    ManeuverEffectKey,
)
from world.mechanics.derived_amounts import DerivedInputs, derived_amount
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.mechanics.models import ModifierCategory
from world.mechanics.services import get_modifier_breakdown
from world.traits.models import CheckOutcome

PER = 5
# A soak of 10 is two steps. The sword's one level of damage sits close enough under the
# bandit's toughness that the row's two points show in the damage; against soak 20 the blow
# would stay at the table's bottom row, where no extra point can show.
SWORD_SOAK = 10
CAP = 6
STRIKE = 100
# The refusal reads "...the target's soak."; the admin page escapes the apostrophe.
SOAK_REFUSAL_SHOWN = "Only a damage modifier can read the target"


@contextmanager
def middle_of_the_range() -> Iterator[None]:
    """Every hit lands in the middle of its damage range, with no grade share added.

    Without it the impact roll's own roll picks the place in the range and its grade adds a
    share of a level, so one blow deals a little more or less each time and two blows cannot
    be compared.
    """
    with (
        patch("world.combat.services.damage_level.roll_fraction", return_value=Decimal("0.5")),
        patch("world.combat.services.damage_level.impact_share", return_value=Decimal(0)),
    ):
        yield


@contextmanager
def steady_hits() -> Iterator[None]:
    """Every roll lands at Success and every hit lands in the middle of its damage range."""
    outcome = CheckOutcome.objects.get(name="Success")
    with force_every_check_outcome(outcome), middle_of_the_range():
        yield


def _soak_menu() -> dict[str, object]:
    return {"amount_input": AmountInput.TARGET_SOAK, "amount_per": PER, "amount_cap": CAP}


def _grant_plate_breaker(sheet, target, *, per: int = PER) -> None:
    """``sheet`` holds "+1 damage per ``per`` of the target's soak, at most +6" on ``target``."""
    distinction = DistinctionFactory(name="Plate-breaker", slug="plate-breaker")
    DistinctionEffectFactory(
        distinction=distinction,
        target=target,
        value_per_rank=1,
        **{**_soak_menu(), "amount_per": per},
    )
    grant_distinction(sheet, distinction, origin=DistinctionOrigin.GM_AWARD)


def _plate_breaker_input(sheet, soak: int) -> int:
    """The points Hobb's Plate-breaker row adds against an opponent whose soak is ``soak``."""
    effect = DistinctionEffect.objects.get(distinction__slug="plate-breaker")
    return derived_amount(sheet, effect, effect.value_per_rank, DerivedInputs(target_soak=soak))


def _make_heavy(technique) -> None:
    """Every damage profile of ``technique`` is Massive: three levels of damage, so a bandit with
    soak (whose toughness grows with it) is not so far above the blow that mitigation reads the
    bottom of its table and the row's points cannot show."""
    for profile in technique.damage_profiles.all():
        profile.damage_size = ModifierSize.MASSIVE
        profile.save(update_fields=["damage_size"])


def _technique_damage_target(name: str = "Any damage"):
    category = ModifierCategory.objects.get_or_create(name=MANEUVER_EFFECT_CATEGORY_NAME)[0]
    return ModifierTargetFactory(category=category, name=name, scope_effect_kind=EffectKind.DAMAGE)


def _set_soak(opponent: CombatOpponent, soak: int) -> None:
    opponent.soak_value = soak
    opponent.save(update_fields=["soak_value"])


class APlateBreakerStrikes(_DamageField):
    """Hobb strikes armored and unarmored opponents with the row on technique damage."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.damage = _technique_damage_target()
        self.blow = self.technique(self.ember, (STRIKE, None))
        _make_heavy(self.blow)

    def hit(self, technique, target=None) -> int:
        """The health ``target`` (the bandit) loses to a strike with ``technique``.

        Every roll of the round lands at Success and the range is pinned, so the same blow
        always deals the same damage (the shared ``strike`` forces only the attack roll).
        """
        target = target or self.bandit
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            self.hobb,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": target.pk},
        )
        self.assertTrue(declared.deferred, declared)
        before = self.health_of(target)
        with steady_hits():
            resolve_round(self.encounter)
        lost = before - self.health_of(target)
        begin_declaration_phase(self.encounter)
        return lost

    def test_soak_twenty_adds_four(self) -> None:
        _set_soak(self.bandit, 20)
        with_no_row = self.hit(self.blow)
        _grant_plate_breaker(self.sheet, self.damage)

        self.assertEqual(_plate_breaker_input(self.sheet, 20), 4)
        self.assertGreater(self.hit(self.blow), with_no_row)

    def test_soak_eighty_is_held_at_the_cap(self) -> None:
        _set_soak(self.bandit, PER * CAP)
        with_no_row = self.hit(self.blow)
        _grant_plate_breaker(self.sheet, self.damage)

        # Exactly six steps (soak 30) and sixteen (soak 80) both read the cap. A bandit with
        # soak 80 stands so far above the blow that its damage cannot show the row, so the cap
        # is read from the row, and the strike on soak 30 shows the cap's six points land.
        self.assertEqual(_plate_breaker_input(self.sheet, PER * CAP), CAP)
        self.assertEqual(_plate_breaker_input(self.sheet, 80), CAP)
        self.assertGreater(self.hit(self.blow), with_no_row)

    def test_an_unarmored_bandit_gives_nothing(self) -> None:
        with_no_row = self.hit(self.blow)
        _grant_plate_breaker(self.sheet, self.damage)

        self.assertEqual(self.hit(self.blow), with_no_row)

    def test_each_opponent_of_an_area_sweep_gets_its_own_number(self) -> None:
        _set_soak(self.bandit, 20)
        archer = CombatOpponentFactory(
            encounter=self.encounter, name="Archer", health=200, max_health=200, soak_value=0
        )
        sweep = self.technique(self.ember, (STRIKE, None), target_type=ActionTargetType.AREA)
        _make_heavy(sweep)

        def lost_by_each() -> tuple[int, int]:
            bandit_before, archer_before = self.health_of(self.bandit), self.health_of(archer)
            self.hit(sweep)
            return (
                bandit_before - self.health_of(self.bandit),
                archer_before - self.health_of(archer),
            )

        bandit_without, archer_without = lost_by_each()
        _grant_plate_breaker(self.sheet, self.damage)
        bandit_with, archer_with = lost_by_each()

        # The row adds to the soaked bandit's loss and nothing to the bare archer's.
        self.assertGreater(bandit_with, bandit_without)
        self.assertEqual(archer_with, archer_without)
        self.assertGreater(archer_with, 0)

    def test_a_vulnerable_bandit_soaks_nothing_so_the_row_adds_nothing(self) -> None:
        _grant_plate_breaker(self.sheet, self.damage)
        self.bandit.vulnerability_rounds_remaining = 5
        self.bandit.save(update_fields=["vulnerability_rounds_remaining"])
        with_no_soak = self.hit(self.blow)
        _set_soak(self.bandit, 20)

        self.assertEqual(self.hit(self.blow), with_no_soak)

    def test_a_condition_with_the_input_adds_the_same(self) -> None:
        _set_soak(self.bandit, 20)
        with_no_row = self.hit(self.blow)
        condition = ConditionTemplateFactory(name="Sundering rage")
        ConditionModifierEffect.objects.create(
            condition=condition, modifier_target=self.damage, value=1, **_soak_menu()
        )
        ConditionInstanceFactory(target=self.hobb, condition=condition, rounds_remaining=50)

        self.assertGreater(self.hit(self.blow), with_no_row)

    def test_away_from_the_damage_step_the_row_reads_nothing(self) -> None:
        _set_soak(self.bandit, 20)
        with_no_row = self.hit(self.blow)
        _grant_plate_breaker(self.sheet, self.damage)
        self.assertGreater(self.hit(self.blow), with_no_row)

        self.assertEqual(get_modifier_breakdown(self.sheet, self.damage).total, 0)

    def test_a_swarm_has_no_soak_even_with_one_authored(self) -> None:
        _grant_plate_breaker(self.sheet, self.damage)
        armored, bare = (
            SwarmOpponentFactory(
                encounter=self.encounter,
                name=name,
                soak_value=soak,
                swarm_count=100,
                max_swarm_count=100,
                body_toughness=2,
            )
            for name, soak in (("Armored rats", 20), ("Bare rats", 0))
        )
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=self.blow.pk, action_slot="focused"
        )
        cleared = []
        for swarm in (armored, bare):
            declared = dispatch_player_action(
                self.hobb,
                ref,
                {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": swarm.pk},
            )
            self.assertTrue(declared.deferred, declared)
            with steady_hits():
                resolve_round(self.encounter)
            begin_declaration_phase(self.encounter)
            cleared.append(100 - CombatOpponent.objects.get(pk=swarm.pk).swarm_count)

        self.assertGreater(cleared[1], 0)
        self.assertEqual(cleared[0], cleared[1])


class APlateBreakerCharges(_WolfFangField):
    """Hobb charges an armored bandit with the row on Charge damage."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_the_charge_adds_four_against_soak_twenty(self) -> None:
        for profile in TechniqueDamageProfile.objects.filter(technique=self.technique):
            profile.damage_size = ModifierSize.MASSIVE
            profile.save(update_fields=["damage_size"])
        _set_soak(self.bandit, 20)
        with middle_of_the_range():
            _, with_no_row = self.charge_and_resolve()
        begin_declaration_phase(self.encounter)
        # The charge closed the distance: set the two apart again for the second.
        place_in_position(self.hobb, self.lane)
        place_in_position(self.bandit.objectdb, self.barn)
        _grant_plate_breaker(self.sheet, self.charge_damage)

        with middle_of_the_range():
            _to_hit, damage = self.charge_and_resolve()

        self.assertGreater(damage, with_no_row)


class APlateBreakerStrikesWithAWeapon(_StrikeField):
    """Hobb's basic Strike reads the bandit's soak (owner ruling, 2026-11-01)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def strike_scoped(self, key: str):
        return ModifierTargetFactory(
            category=ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME),
            name=f"Strike: {key}",
            scope_maneuver_effect=get_maneuver_effect(key),
        )

    def a_sword_strike_twice(self, target) -> tuple[int, int]:
        """The damage of a sword Strike on the bandit, before and after Hobb holds the row."""
        sword = self.equip_sword()
        _set_soak(self.bandit, SWORD_SOAK)
        with middle_of_the_range():
            before, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)
        begin_declaration_phase(self.encounter)
        _grant_plate_breaker(self.sheet, target)
        # The first blow wore the sword against the tougher bandit (recoil, #5350); a worn-out
        # sword would deal less, so it is whole again for the second.
        sword.durability = sword.template.max_durability
        sword.save()
        with middle_of_the_range():
            after, _rolled = self.strike_and_resolve("Success", "Success", weapon_id=sword.pk)
        return before, after

    def test_a_sword_strike_with_the_row_on_any_damage_hits_harder(self) -> None:
        with_no_row, with_the_row = self.a_sword_strike_twice(_technique_damage_target())

        self.assertGreater(with_the_row, with_no_row)

    def test_a_sword_strike_with_the_row_on_strike_base_damage_hits_harder(self) -> None:
        with_no_row, with_the_row = self.a_sword_strike_twice(
            self.strike_scoped(ManeuverEffectKey.STRIKE_BASE_DAMAGE)
        )

        self.assertGreater(with_the_row, with_no_row)

    def test_bare_hands_get_through_soak_four(self) -> None:
        _set_soak(self.bandit, 4)
        with middle_of_the_range():
            with_no_row, _rolled = self.strike_and_resolve("Success", "Success")
        begin_declaration_phase(self.encounter)
        bare = self.strike_scoped(ManeuverEffectKey.STRIKE_BARE_HANDS_DAMAGE)
        _grant_plate_breaker(self.sheet, bare, per=1)

        with middle_of_the_range():
            with_the_row, _rolled = self.strike_and_resolve("Success", "Success")

        self.assertGreater(with_the_row, with_no_row)


class APlateBreakerInADuel(_DamageField):
    """Hobb duels Vex, who wears armor with soak 10; he strikes her mirror."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        # Hobb leaves the bandit fight for the duel.
        CombatParticipant.objects.get(encounter=self.encounter, character_sheet=self.sheet).delete()
        self.vex = self.make_player("Vex", room=self.yard)
        self.plate = ItemInstanceFactory(
            template=ItemTemplateFactory(
                gear_archetype=GearArchetype.HEAVY_ARMOR,
                base_armor_soak=10,
                max_durability=30,
                name="Vex's plate",
            ),
            durability=30,
        )
        EquippedItemFactory(
            character=self.vex.sheet_data,
            item_instance=self.plate,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.vex.equipped_items.invalidate()
        self.duel = create_pvp_duel(self.sheet, self.vex.sheet_data, self.yard)
        self.mirror = self.duel.opponents.get(
            mirrors_participant__character_sheet=self.vex.sheet_data
        )
        # A mirror's health comes from her vitals; give it room so one hit does not end the duel.
        self.mirror.health = self.mirror.max_health = 500
        self.mirror.save(update_fields=["health", "max_health"])

    def strike_the_mirror(self) -> int:
        """The health Hobb's strike takes off Vex's mirror this round."""
        blow = self.technique(self.ember, (STRIKE, None))
        before = self.health_of(self.mirror)
        ref = ActionRef(backend=ActionBackend.COMBAT, technique_id=blow.pk, action_slot="focused")
        declared = dispatch_player_action(
            self.hobb,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": self.mirror.pk},
        )
        self.assertTrue(declared.deferred, declared)

        with steady_hits():
            resolve_round(self.duel)

        lost = before - self.health_of(self.mirror)
        begin_declaration_phase(self.duel)
        return lost

    def test_her_mirror_takes_the_row_through_her_armor(self) -> None:
        with_no_row = self.strike_the_mirror()
        # One point per point of soak: her soak 10 reaches the cap, +6.
        _grant_plate_breaker(self.sheet, _technique_damage_target(), per=1)

        with_the_row = self.strike_the_mirror()

        self.assertGreater(with_the_row, with_no_row)


class TheSoakInputOnTheEffectAdminPage(_WolfFangField):
    """Staff give the input to Charge damage, and are refused on to-hit and on a check."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()
        self.distinction = DistinctionFactory(name="Plate-breaker", slug="plate-breaker")

    def save_effect(self, target):
        data = {
            "distinction": self.distinction.pk,
            "target": target.pk,
            "value_per_rank": "1",
            "amplifies_sources_by": "",
            "modifier_size": "",
            "description": "",
            "amount_input": AmountInput.TARGET_SOAK,
            "amount_per": str(PER),
            "amount_cap": str(CAP),
            "amount_check_type": "",
            "amount_thread_trait": "",
            "amount_thread_facet": "",
            "rank_sizes-TOTAL_FORMS": "0",
            "rank_sizes-INITIAL_FORMS": "0",
            "rank_sizes-MIN_NUM_FORMS": "0",
            "rank_sizes-MAX_NUM_FORMS": "1000",
        }
        return self.client.post(reverse("admin:arxii_distinctioneffect_add"), data)

    def test_charge_damage_takes_the_input(self) -> None:
        response = self.save_effect(self.charge_damage)

        self.assertEqual(response.status_code, 302, response.content)
        effect = DistinctionEffect.objects.get(distinction=self.distinction)
        self.assertEqual(
            (effect.amount_input, effect.amount_per, effect.amount_cap),
            (AmountInput.TARGET_SOAK, PER, CAP),
        )

    def test_technique_damage_takes_the_input(self) -> None:
        response = self.save_effect(_technique_damage_target())

        self.assertEqual(response.status_code, 302, response.content)
        effect = DistinctionEffect.objects.get(distinction=self.distinction)
        self.assertEqual(effect.amount_input, AmountInput.TARGET_SOAK)

    def test_a_to_hit_target_is_refused(self) -> None:
        to_hit = ModifierTargetFactory(
            category=ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME),
            name="Charge: to hit",
            scope_maneuver_effect=get_maneuver_effect(ManeuverEffectKey.CHARGE_TO_HIT),
        )

        response = self.save_effect(to_hit)

        self.assertContains(response, SOAK_REFUSAL_SHOWN)
        self.assertFalse(DistinctionEffect.objects.filter(distinction=self.distinction).exists())

    def test_a_check_target_is_refused(self) -> None:
        check_target = ModifierTargetFactory(
            name="Athletics",
            category=ModifierCategoryFactory(name="check"),
            target_check_type=CheckTypeFactory(name="Athletics"),
        )

        response = self.save_effect(check_target)

        self.assertContains(response, SOAK_REFUSAL_SHOWN)
        self.assertFalse(DistinctionEffect.objects.filter(distinction=self.distinction).exists())
