"""Journeys for a modifier on a technique's damage (#4822).

Hobb is a fighter in the Yard against a bandit with 200 health and no resistances. Every check
in the round is forced to Success, the attack roll and the impact roll alike, so the same hit
always deals the same damage. A technique's damage profile is only the mark that it deals
damage: how much comes from Hobb's level and the damage ranges, so two techniques of the same
size deal the same. Hobb declares a technique through the web client's combat dispatch, the
round resolves, and the bandit's lost health is what the hit dealt. A "+N damage" modifier is a
ModifierTarget in the maneuver effect category with the damage effect kind, granted to Hobb
through a distinction. Each journey strikes first with no modifier and then with it, so the
numbers it compares are the same hit before and after.

Expected results come from the spec, not from running the code:

* A "+4 damage" modifier scoped to gift Ember and to Fire raises a Fire hit from an Ember
  technique. A Fire hit from another gift and a Cold hit from an Ember technique stay as they
  were (the bonus is not added when any scope fails to match).
* A kind-only damage modifier counts once for the hit, however many damage profiles the
  technique has (maintainer ruling 2026-12-07: the profiles share one hit level): a technique
  with two profiles gains less than twice what a technique with one gains.
* An area technique applies the modifier to each opponent it hits.
* A "-50 damage" modifier cannot heal: a landed hit still deals at least 1, and less than it
  dealt unmodified.
* Untyped damage is Physical. A "+3 damage, Physical" modifier raises an untyped profile, and
  leaves a Fire hit alone.
* A charge reads its own damage target for the catalog's Charge damage (5). A kind-only "+3
  damage" modifier already reaches a charge through the technique's damage, so a charge deals
  the same as a charge whose catalog base is 5 + 3 = 8: the +3 is counted once, not twice.
"""

from __future__ import annotations

from actions.constants import ActionBackend, ActionTargetType
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from integration_tests.test_charge_effect_journeys import DAMAGE, _ChargeField
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ActionCategory, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatOpponent
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageTypeFactory
from world.distinctions.factories import DistinctionEffectFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.magic.models import Gift, Technique
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, EffectKind
from world.mechanics.factories import (
    CharacterModifierFactory,
    DistinctionModifierSourceFactory,
    ModifierTargetFactory,
)
from world.mechanics.models import ModifierCategory, ModifierTarget
from world.scenes.constants import RoundStatus
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.services import get_vitals_consequence_config


def grant_damage_modifier(sheet, name: str, value: int, **scopes: object) -> ModifierTarget:
    """``sheet`` holds a ``value`` modifier on a damage target scoped by ``scopes``."""
    category = ModifierCategory.objects.get_or_create(name=MANEUVER_EFFECT_CATEGORY_NAME)[0]
    target = ModifierTargetFactory(
        category=category, name=name, scope_effect_kind=EffectKind.DAMAGE, **scopes
    )
    CharacterModifierFactory(
        character=sheet,
        target=target,
        value=value,
        source=DistinctionModifierSourceFactory(
            distinction_effect=DistinctionEffectFactory(target=target)
        ),
    )
    return target


class _DamageField(JourneyCase):
    """Hobb in the Yard, striking a bandit with techniques of his own. Holds no tests, so a
    journey module that builds on it does not rerun these."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.yard = self.make_room("The Yard")
        self.hobb = self.make_player("Hobb", room=self.yard)
        self.sheet = self.hobb.sheet_data
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=self.sheet, current=20, maximum=30)
        self.check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.check_type, trait=StatTraitFactory(), weight=1)
        self.fire = DamageTypeFactory(name="Fire")
        self.cold = DamageTypeFactory(name="Cold")
        self.ember = GiftFactory(name="Ember")
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.yard
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.bandit = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit", health=200, max_health=200
        )

    def technique(
        self,
        gift: Gift,
        *profiles: tuple[int, object],
        target_type: str = ActionTargetType.SINGLE,
    ) -> Technique:
        """A technique of ``gift`` with one Large damage profile per ``(_, type)`` given.

        The first item of each pair is not read: every profile is the factory's Large size.
        """
        technique = TechniqueFactory(
            gift=gift,
            target_type=target_type,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.check_type),
        )
        for _damage, damage_type in profiles:
            TechniqueDamageProfileFactory(
                technique=technique,
                damage_type=damage_type,
                minimum_success_level=1,
                uses_equipped_weapon=False,
            )
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        return technique

    def strike(self, technique: Technique) -> int:
        """Hobb strikes the bandit with ``technique`` for a round; the damage dealt."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            self.hobb,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": self.bandit.pk},
        )
        self.assertTrue(declared.deferred, declared)
        before = self.bandit_health()
        # Forced in the check service itself, so the impact roll lands at Success too.
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(self.encounter)
        damage = before - self.bandit_health()
        begin_declaration_phase(self.encounter)
        return damage

    def bandit_health(self) -> int:
        return CombatOpponent.objects.get(pk=self.bandit.pk).health

    def health_of(self, opponent: CombatOpponent) -> int:
        return CombatOpponent.objects.get(pk=opponent.pk).health

    def designate_physical(self) -> None:
        config = get_vitals_consequence_config()
        config.physical_damage_type = DamageTypeFactory(name="Physical")
        config.save(update_fields=["physical_damage_type"])


class TechniqueDamageModifiers(_DamageField):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_gift_and_type_scoped_bonus_raises_matching_hit(self) -> None:
        ember_fire = self.technique(self.ember, (6, self.fire))
        frost_fire = self.technique(GiftFactory(name="Frost"), (6, self.fire))
        ember_cold = self.technique(self.ember, (6, self.cold))
        plain = {
            "ember fire": self.strike(ember_fire),
            "frost fire": self.strike(frost_fire),
            "ember cold": self.strike(ember_cold),
        }
        self.assertGreater(min(plain.values()), 0)
        grant_damage_modifier(
            self.sheet, "Ember fire", 4, scope_gift=self.ember, scope_damage_type=self.fire
        )

        self.assertGreater(self.strike(ember_fire), plain["ember fire"])
        self.assertEqual(self.strike(frost_fire), plain["frost fire"])
        self.assertEqual(self.strike(ember_cold), plain["ember cold"])

    def test_bonus_counts_once_however_many_profiles_the_technique_has(self) -> None:
        twin = self.technique(self.ember, (6, self.fire), (4, self.cold))
        single = self.technique(self.ember, (6, self.fire))
        twin_plain = self.strike(twin)
        single_plain = self.strike(single)
        # A +20 is large enough that rounding to whole health points cannot hide the rule.
        grant_damage_modifier(self.sheet, "Any damage", 20)

        twin_gain = self.strike(twin) - twin_plain
        single_gain = self.strike(single) - single_plain

        self.assertGreater(single_gain, 0)
        # The two profiles share one hit level, so the modifier raises it once: counted for
        # each profile it would double what the single-profile technique gains.
        self.assertLess(twin_gain, 2 * single_gain, "the bonus counts once for the hit")

    def test_bonus_raises_the_hit_on_every_opponent_of_an_area_technique(self) -> None:
        second = CombatOpponentFactory(
            encounter=self.encounter, name="Archer", health=200, max_health=200
        )
        sweep = self.technique(self.ember, (6, self.fire), target_type=ActionTargetType.AREA)
        self.strike(sweep)
        plain = (200 - self.bandit_health(), 200 - self.health_of(second))
        self.assertGreater(min(plain), 0)
        grant_damage_modifier(self.sheet, "Any damage", 2)

        self.strike(sweep)

        self.assertGreater(200 - self.bandit_health() - plain[0], plain[0])
        self.assertGreater(200 - self.health_of(second) - plain[1], plain[1])

    def test_a_large_negative_modifier_floors_the_hit_at_nothing(self) -> None:
        blow = self.technique(self.ember, (6, self.fire))
        plain = self.strike(blow)
        grant_damage_modifier(self.sheet, "Dulled", -50)

        dulled = self.strike(blow)

        self.assertGreaterEqual(dulled, 1, "a landed hit never heals and never deals less than 1")
        self.assertLess(dulled, plain)

    def test_untyped_profile_matches_physical_scope(self) -> None:
        self.designate_physical()
        untyped = self.technique(self.ember, (5, None))
        fire = self.technique(self.ember, (6, self.fire))
        untyped_plain = self.strike(untyped)
        fire_plain = self.strike(fire)
        grant_damage_modifier(
            self.sheet,
            "Physical damage",
            3,
            scope_damage_type=get_vitals_consequence_config().physical_damage_type,
        )

        self.assertGreater(self.strike(untyped), untyped_plain)
        self.assertEqual(self.strike(fire), fire_plain)


class ChargeCountsAKindWideDamageTargetOnce(_ChargeField):
    def test_charge_counts_kind_damage_once(self) -> None:
        # A charge whose flat catalog base is 5 + 3: what the charge deals with the +3 counted
        # once, as the base's points on their own.
        self.set_flat_charge_damage(DAMAGE + 3)
        baseline_to_hit, counted_once = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(DAMAGE)
        grant_damage_modifier(self.sheet, "Any damage", 3)

        to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, counted_once)
        self.assertEqual(to_hit, baseline_to_hit)
