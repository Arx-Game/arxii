"""Journeys for a charge that reads the maneuver effect catalog (#4783).

Hobb is a mounted rider in a fight at the Steading, three positions in a row (Lane - Barn -
Yard); the bandit stands in the Barn. He charges with ``combat_charge`` through the web
dispatch, the round resolves with every check forced to Success, and the numbers read back are
what his charge added to the roll (the ``extra_modifiers`` the attack check was rolled with)
and what it did to the bandit's health. His technique is a trace of damage, so almost all the
bandit's lost health is what the charge adds. Every check, the impact roll included, lands at
Success, so the same charge always deals the same damage.

Expected values are the catalog's defaults and the spec: a charge adds +10 to hit and +5
damage points, doubled by a lance (the base only; a modifier is never doubled); its reach is 5
hops. A vow's stat scaling of +1 per 10 levels on a Charge damage target, at thread level 30,
adds 3 points (a lance does not double it: 5 x 2 + 3 = 13). Staff change a base on the Maneuver
effect admin page and the next charge uses it. A charge's damage points are worked into a hit
the same way whatever they are made of, so two charges with the same points deal the same
damage: the journeys compare a charge with a modifier against a charge whose catalog base holds
the same points by itself.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING
from unittest.mock import patch

from django.urls import reverse

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.areas.positioning.services import (
    connect_positions,
    create_position,
    place_in_position,
)
from world.checks.constants import ModifierSize
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.services import perform_check
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.combat.constants import ActionCategory, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatOpponent
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_mounted_combat import _equip_weapon, _mount
from world.companions.mount_content import ensure_mount_conditions
from world.covenants.constants import CovenantType
from world.covenants.factories import CovenantFactory, CovenantRoleFactory, engage_vow_with_thread
from world.covenants.models import VowStatScaling
from world.distinctions.factories import DistinctionEffectFactory
from world.items.constants import GearArchetype
from world.magic.constants import TechniqueReach
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.mechanics.constants import (
    MANEUVER_EFFECT_CATEGORY_NAME,
    EffectKind,
    ManeuverEffectKey,
)
from world.mechanics.factories import (
    CharacterModifierFactory,
    DistinctionModifierSourceFactory,
    ModifierTargetFactory,
    ObjectPropertyFactory,
    PropertyFactory,
)
from world.mechanics.maneuver_effects import ensure_maneuver_effects, get_maneuver_effect
from world.mechanics.models import ModifierCategory
from world.scenes.constants import RoundStatus
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

if TYPE_CHECKING:
    from collections.abc import Iterator

DAMAGE = 5
#: The legacy flat catalog to-hit (a sized row, the default, reads a share of a level instead).
TO_HIT = 10
NOT_REACHABLE = "Cannot charge: the target is not reachable."


class _ChargeField(SeededLevelLadderMixin, JourneyCase):
    """Hobb, mounted at the Lane, and a bandit in the Barn with a Yard behind it."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ensure_mount_conditions()
        ensure_maneuver_effects()
        self.steading = self.make_room("The Steading")
        self.hobb = self.make_player("Hobb", room=self.steading)
        self.sheet = self.hobb.sheet_data
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=self.sheet, current=20, maximum=30)

        self.attack_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.attack_check, trait=StatTraitFactory(), weight=1)
        # A technique with a trace of damage of its own: what the bandit loses is the charge's.
        self.technique = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.attack_check),
            # A rider strikes what stands beside him: a technique that reaches anywhere would
            # be a ranged blow at his own position once the charge ends, which needs no roll.
            reach=TechniqueReach.ADJACENT,
        )
        TechniqueDamageProfileFactory(
            technique=self.technique,
            damage_size=ModifierSize.TRACE,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=False,
        )
        CharacterTechniqueFactory(character=self.sheet, technique=self.technique)

        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.steading
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.bandit = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit", health=200, max_health=200
        )
        self.lane = create_position(self.steading, "Lane")
        self.barn = create_position(self.steading, "Barn")
        self.yard = create_position(self.steading, "Yard")
        connect_positions(self.lane, self.barn)
        connect_positions(self.barn, self.yard)
        place_in_position(self.hobb, self.lane)
        place_in_position(self.bandit.objectdb, self.barn)
        _mount(self.hobb)

    def charge(self):
        return self.web(
            self.hobb,
            "combat_charge",
            opponent_id=self.bandit.pk,
            technique_id=self.technique.pk,
        )

    @contextmanager
    def success_recording_to_hit(self) -> Iterator[list[int]]:
        """Every check lands at Success; the list gets what each attack was rolled with."""
        outcome = CheckOutcome.objects.get(name="Success")
        rolled: list[int] = []

        def forced(character, check_type, *args, **kwargs):
            # The hit roll carries the charge's modifiers; the impact roll that follows a
            # landed hit carries none.
            if check_type == self.attack_check and "extra_modifiers" in kwargs:
                rolled.append(kwargs["extra_modifiers"])
            with force_check_outcome(outcome):
                return perform_check(character, check_type, *args, **kwargs)

        # The hit roll goes through the combat services' name, the impact roll through the
        # check services' own.
        with (
            patch("world.combat.services.perform_check", side_effect=forced),
            patch("world.checks.services.perform_check", side_effect=forced),
        ):
            yield rolled

    def charge_and_resolve(self) -> tuple[int, int]:
        """Declare the charge, resolve the round; return (what it added to hit, damage)."""
        result = self.charge()
        self.assertTrue(result.detail.success, result.detail.message)
        before = CombatOpponent.objects.get(pk=self.bandit.pk).health
        with self.success_recording_to_hit() as rolled:
            resolve_round(self.encounter)
        after = CombatOpponent.objects.get(pk=self.bandit.pk).health
        self.assertEqual(len(rolled), 1)
        return rolled[0], before - after

    def next_round(self) -> None:
        """Open the next declaration phase, with the rider back at the Lane (a charge ends
        beside its target)."""
        begin_declaration_phase(self.encounter)
        place_in_position(self.hobb, self.lane)

    def set_flat_charge_damage(self, points: int) -> None:
        """Staff clear the size of the catalog's Charge damage and set its flat points.

        A sized row is a share of a level and ignores its flat points; a row with no size
        keeps them (#5424), so ``points`` is then the whole of the charge's own damage.
        """
        row = get_maneuver_effect(ManeuverEffectKey.CHARGE_DAMAGE)
        row.size = None
        row.base_value = points
        row.save()

    def swear_to_charge_harder(self, bonus_per_level: int = 1, thread_level: int = 30) -> None:
        """Hobb engages a vow at ``thread_level`` that scales Charge damage per 10 levels."""
        category = ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME)
        target = ModifierTargetFactory(
            category=category,
            name="Charge damage vow",
            scope_maneuver_effect=get_maneuver_effect(ManeuverEffectKey.CHARGE_DAMAGE),
        )
        # No blend weight: the vow helps the charge alone, never the technique it rides on.
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE, crown_weight=0)
        engage_vow_with_thread(
            self.sheet,
            role,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=thread_level,
        )
        VowStatScaling.objects.create(
            covenant_role=role, modifier_target=target, bonus_per_level=bonus_per_level
        )


def _grant_damage_target(sheet, **scopes: object) -> None:
    """``sheet`` holds a +5 modifier on a damage target scoped by ``scopes``."""
    category = ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME)
    target = ModifierTargetFactory(category=category, scope_effect_kind=EffectKind.DAMAGE, **scopes)
    CharacterModifierFactory(
        character=sheet,
        target=target,
        value=5,
        source=DistinctionModifierSourceFactory(
            distinction_effect=DistinctionEffectFactory(target=target)
        ),
    )


class ChargeReadsTheCatalog(_ChargeField):
    def test_unmodified_charge_matches_today(self) -> None:
        self.set_flat_charge_damage(0)
        _to_hit, nothing = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        _to_hit, flat = self.charge_and_resolve()

        self.assertGreater(nothing, 0, "the technique's own trace of damage lands")
        self.assertGreater(flat, nothing, "the charge adds its catalog damage")

    def test_a_technique_scoped_damage_target_leaves_the_charge_alone(self) -> None:
        # A "+5 damage" modifier scoped to the Ember gift is a technique-damage modifier; the
        # charge technique's gift is not Ember, and a maneuver reader never matches a
        # technique-scoped target anyway. Spec: the charge stays at the baseline.
        baseline_to_hit, baseline = self.charge_and_resolve()
        self.next_round()
        _grant_damage_target(self.sheet, name="Ember damage", scope_gift=GiftFactory(name="Ember"))

        to_hit, damage = self.charge_and_resolve()

        self.assertEqual(to_hit, baseline_to_hit)
        self.assertEqual(damage, baseline)

    def test_an_opponent_scoped_target_leaves_the_charge_alone(self) -> None:
        # The rider holds "+5 damage against abyssal" and the charged bandit is abyssal.
        # Charge's own damage term reads only "Charge: damage" targets, never a kind target,
        # so it stays at its 5. The technique carries one damage profile, and a damage
        # modifier counts once per profile: that profile gains the +5. Spec: 5 (Charge) + 5
        # (the profile) = 10 points, the +5 counted once. Counted twice (also by Charge's
        # term) it would be 15. A flat catalog base of 10 is those 10 points on its own.
        self.set_flat_charge_damage(DAMAGE + 5)
        baseline_to_hit, counted_once = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        abyssal = PropertyFactory(name="Abyssal")
        ObjectPropertyFactory(object=self.bandit.objectdb, property=abyssal)
        _grant_damage_target(self.sheet, name="Damage vs abyssal", scope_opponent_property=abyssal)

        to_hit, damage = self.charge_and_resolve()

        self.assertEqual(to_hit, baseline_to_hit)
        self.assertEqual(damage, counted_once)

    def test_unmodified_lance_charge_doubles_both(self) -> None:
        plain_to_hit, plain_damage = self.charge_and_resolve()
        self.next_round()
        _equip_weapon(self.hobb, archetype=GearArchetype.LANCE)

        to_hit, damage = self.charge_and_resolve()

        self.assertGreater(plain_to_hit, 0)
        self.assertEqual(to_hit, 2 * plain_to_hit)
        # A share of a level doubled can round to the same hit; the flat journey below pins the
        # doubling itself.
        self.assertGreaterEqual(damage, plain_damage)

    def test_a_flat_charge_doubles_with_a_lance(self) -> None:
        # With no size on the row, the lance doubles the flat base: 2 x 5 points.
        self.set_flat_charge_damage(2 * DAMAGE)
        _to_hit, doubled_base = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        _equip_weapon(self.hobb, archetype=GearArchetype.LANCE)

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, doubled_base)

    def test_vow_scaled_charge_damage(self) -> None:
        to_hit_before, unsworn = self.charge_and_resolve()
        self.next_round()
        self.swear_to_charge_harder()

        to_hit, damage = self.charge_and_resolve()

        self.assertGreater(damage, unsworn)
        self.assertEqual(to_hit, to_hit_before)

    def test_a_vow_adds_its_points_to_a_flat_charge(self) -> None:
        # The vow adds 3 points: the same as a flat catalog base of 5 + 3.
        self.set_flat_charge_damage(DAMAGE + 3)
        _to_hit, three_more_points = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        self.swear_to_charge_harder()

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, three_more_points)

    def test_a_lance_doubles_only_the_base_not_the_vow(self) -> None:
        self.swear_to_charge_harder()
        # No lance, a flat base of 10 and the vow's 3: the 13 points a lance makes of base 5.
        self.set_flat_charge_damage(2 * DAMAGE)
        _to_hit, thirteen = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        _equip_weapon(self.hobb, archetype=GearArchetype.LANCE)

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, thirteen)

    def test_a_negative_vow_is_floored_once_on_a_lances_whole_total(self) -> None:
        self.swear_to_charge_harder(bonus_per_level=-8, thread_level=10)  # a -8 modifier
        # No lance, a flat base of 10 less the -8: the 2 points a lance makes of 5 x 2 - 8.
        self.set_flat_charge_damage(2 * DAMAGE)
        _to_hit, two_points = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        _equip_weapon(self.hobb, archetype=GearArchetype.LANCE)

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, two_points)

    def test_a_negative_vow_floors_an_unlanced_charge_at_nothing(self) -> None:
        self.set_flat_charge_damage(0)
        _to_hit, nothing = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        self.swear_to_charge_harder(bonus_per_level=-8, thread_level=10)

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, nothing)

    def test_edited_base_value_is_used(self) -> None:
        self.set_flat_charge_damage(0)
        _to_hit, nothing = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(7)
        _to_hit, seven = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        self.sign_in_staff()
        row = get_maneuver_effect(ManeuverEffectKey.CHARGE_DAMAGE)

        response = self.client.post(
            reverse("admin:arxii_maneuvereffect_change", args=[row.pk]),
            {"base_value": "7", "notes": ""},
        )
        self.assertEqual(response.status_code, 302, response.content)

        _to_hit, damage = self.charge_and_resolve()
        self.assertGreater(seven, nothing)
        self.assertEqual(damage, seven, "the next charge uses the edited base")

    def test_charge_reach_reads_catalog(self) -> None:
        place_in_position(self.bandit.objectdb, self.yard)  # two hops from the Lane
        reach = get_maneuver_effect(ManeuverEffectKey.CHARGE_REACH)
        reach.base_value = 1
        reach.save()

        refused = self.charge()

        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, NOT_REACHABLE)

    def test_the_default_reach_still_covers_two_hops(self) -> None:
        place_in_position(self.bandit.objectdb, self.yard)

        result = self.charge()

        self.assertTrue(result.detail.success, result.detail.message)
