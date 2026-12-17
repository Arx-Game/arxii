"""Journeys for a damage modifier narrowed by who it lands on (#4823).

Hobb is a fighter in the Yard against a bandit and an archer, each with 200 health and no
resistances. Every check in the round is forced to Success, the impact roll included, so the
same hit always deals the same damage, and a technique's damage profile is only the mark that
it deals damage (how much comes from Hobb's level and the damage ranges). Hobb declares a
technique through the web client's combat dispatch, the round resolves, and the health an
opponent lost is what the hit dealt. A "+N damage against X" modifier is a ModifierTarget in the
maneuver effect category with the damage effect kind and an opponent scope, granted to Hobb
through a distinction. Each journey strikes first with no modifier and then with it, so the
numbers it compares are the same hit before and after.

Expected results come from the spec, not from running the code:

* "+5 damage against abyssal" raises an area Fire hit on the abyssal archer and leaves the
  bandit as it was.
* An opponent whose abyssal comes from an active condition (the condition template grants the
  property) counts. While that condition is suppressed it does not.
* "+2 damage against Bleeding" raises a hit while the bandit has the Bleeding condition, and
  not once it is gone.
* A player character fought as an opponent (a mirror whose object is the PC's Character) with
  an abyssal tag on the primary persona counts.
* The bonus counts once per damage profile, as the technique's other damage modifiers do: a
  technique with two profiles gains more from it than one with a single profile.
* A technique scope and an opponent scope on one target both have to hold: "+5 damage against
  abyssal, from Ember Fire" raises an Ember Fire area hit on the abyssal archer, leaves the
  non-abyssal bandit alone, and leaves the same hit from another gift alone.
* The bonus stacks with the defender's own Property damage modifier (Abyssal takes more from
  Fire): the archer loses more than the bandit with the property alone, and more again with
  the attacker's modifier as well.
* With no opponent-scoped target in the game, no opponent's facts are read.
"""

from __future__ import annotations

from unittest.mock import patch

from actions.constants import ActionTargetType
from integration_tests.test_technique_effect_damage_journeys import (
    _DamageField,
    grant_damage_modifier,
)
from world.combat.factories import CombatOpponentFactory
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.magic.factories import GiftFactory
from world.mechanics.effect_targets import opponent_facts
from world.mechanics.factories import (
    ObjectPropertyFactory,
    PropertyDamageModifierFactory,
    PropertyFactory,
)
from world.mechanics.property_reader import forget_listed_properties


class OpponentScopedDamage(_DamageField):
    """Hobb strikes opponents that carry (or do not carry) what a modifier names."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.abyssal = PropertyFactory(name="Abyssal")
        self.bleeding = ConditionTemplateFactory(name="Bleeding")
        self.archer = CombatOpponentFactory(
            encounter=self.encounter, name="Archer", health=200, max_health=200
        )
        self.sweep = self.technique(self.ember, (6, self.fire), target_type=ActionTargetType.AREA)

    def lost_health(self, opponent) -> int:
        return 200 - self.health_of(opponent)

    def strike_and_read(self, technique, *opponents) -> dict:
        """Strike with ``technique`` and return what each opponent lost to this strike alone."""
        before = {o.pk: self.lost_health(o) for o in opponents}
        self.strike(technique)
        return {o.pk: self.lost_health(o) - before[o.pk] for o in opponents}

    def test_vs_abyssal_only_raises_the_abyssal_opponent(self) -> None:
        ObjectPropertyFactory(object=self.archer.objectdb, property=self.abyssal)
        plain = self.strike_and_read(self.sweep, self.archer, self.bandit)
        self.assertEqual(plain[self.archer.pk], plain[self.bandit.pk], "no modifier yet")
        grant_damage_modifier(self.sheet, "Vs abyssal", 5, scope_opponent_property=self.abyssal)

        raised = self.strike_and_read(self.sweep, self.archer, self.bandit)

        self.assertGreater(raised[self.archer.pk], plain[self.archer.pk])
        self.assertEqual(raised[self.bandit.pk], plain[self.bandit.pk])

    def test_condition_granted_abyssal_counts(self) -> None:
        marked = ConditionTemplateFactory(name="Marked by the Abyss")
        marked.properties.add(self.abyssal)
        instance = ConditionInstanceFactory(
            target=self.archer.objectdb, condition=marked, rounds_remaining=50
        )
        plain = self.strike_and_read(self.sweep, self.archer, self.bandit)
        grant_damage_modifier(self.sheet, "Vs abyssal", 5, scope_opponent_property=self.abyssal)

        counted = self.strike_and_read(self.sweep, self.archer, self.bandit)
        self.assertGreater(counted[self.archer.pk], plain[self.archer.pk])
        self.assertEqual(counted[self.bandit.pk], plain[self.bandit.pk])

        instance.is_suppressed = True
        instance.save(update_fields=["is_suppressed"])
        suppressed = self.strike_and_read(self.sweep, self.archer, self.bandit)
        self.assertEqual(suppressed[self.archer.pk], plain[self.archer.pk])

    def test_vs_bleeding_applies_only_while_bleeding(self) -> None:
        blow = self.technique(self.ember, (6, self.fire))
        plain = self.strike(blow)
        grant_damage_modifier(self.sheet, "Vs bleeding", 2, scope_opponent_condition=self.bleeding)
        wound = ConditionInstanceFactory(
            target=self.bandit.objectdb, condition=self.bleeding, rounds_remaining=50
        )

        self.assertGreater(self.strike(blow), plain)

        wound.delete()
        self.assertEqual(self.strike(blow), plain)

    def test_a_pc_opponent_with_an_abyssal_tag_counts(self) -> None:
        vex = self.make_player("Vex", room=self.yard)
        mirror = CombatOpponentFactory(
            encounter=self.encounter,
            name="Vex",
            persona=vex.sheet_data.primary_persona,
            health=200,
            max_health=200,
        )
        plain = self.strike_and_read(self.sweep, mirror, self.bandit)
        grant_damage_modifier(self.sheet, "Vs abyssal", 5, scope_opponent_property=self.abyssal)
        persona = vex.sheet_data.primary_persona
        persona.properties.add(self.abyssal)
        # A tag is a plain many-to-many: its writer drops the persona's cached list of tags,
        # as the admin page that tags a persona does, or the earlier strike's empty list stays.
        forget_listed_properties(persona)

        raised = self.strike_and_read(self.sweep, mirror, self.bandit)

        self.assertGreater(raised[mirror.pk], plain[mirror.pk])
        self.assertEqual(raised[self.bandit.pk], plain[self.bandit.pk])

    def test_the_bonus_counts_once_per_profile(self) -> None:
        twin = self.technique(self.ember, (6, self.fire), (4, self.cold))
        single = self.technique(self.ember, (6, self.fire))
        ObjectPropertyFactory(object=self.bandit.objectdb, property=self.abyssal)
        twin_plain = self.strike(twin)
        single_plain = self.strike(single)
        grant_damage_modifier(self.sheet, "Vs abyssal", 5, scope_opponent_property=self.abyssal)

        twin_gain = self.strike(twin) - twin_plain
        single_gain = self.strike(single) - single_plain

        self.assertGreater(single_gain, 0)
        self.assertGreater(twin_gain, single_gain, "each profile counts the bonus")

    def test_a_combined_technique_and_opponent_scope(self) -> None:
        ObjectPropertyFactory(object=self.archer.objectdb, property=self.abyssal)
        frost_sweep = self.technique(
            GiftFactory(name="Frost"), (6, self.fire), target_type=ActionTargetType.AREA
        )
        ember_plain = self.strike_and_read(self.sweep, self.archer, self.bandit)
        frost_plain = self.strike_and_read(frost_sweep, self.archer, self.bandit)
        grant_damage_modifier(
            self.sheet,
            "Ember fire vs abyssal",
            5,
            scope_gift=self.ember,
            scope_damage_type=self.fire,
            scope_opponent_property=self.abyssal,
        )

        # An Ember Fire area hit: the abyssal archer takes more, the bandit as before.
        ember = self.strike_and_read(self.sweep, self.archer, self.bandit)
        self.assertGreater(ember[self.archer.pk], ember_plain[self.archer.pk])
        self.assertEqual(ember[self.bandit.pk], ember_plain[self.bandit.pk])

        # The same hit from another gift fails the technique half of the scope: no change.
        frost = self.strike_and_read(frost_sweep, self.archer, self.bandit)
        self.assertEqual(frost, frost_plain)

    def test_opponent_scope_stacks_with_a_defender_property_damage_modifier(self) -> None:
        ObjectPropertyFactory(object=self.archer.objectdb, property=self.abyssal)
        plain = self.strike_and_read(self.sweep, self.archer, self.bandit)
        PropertyDamageModifierFactory(
            property=self.abyssal, damage_type=self.fire, modifier_value=2
        )

        # No attacker modifier yet: the archer's property takes more Fire than the bandit.
        property_only = self.strike_and_read(self.sweep, self.archer, self.bandit)
        self.assertGreater(property_only[self.archer.pk], plain[self.archer.pk])
        self.assertEqual(property_only[self.bandit.pk], plain[self.bandit.pk])

        # "+5 damage against abyssal" on top: more again on the archer, none on the bandit.
        grant_damage_modifier(self.sheet, "Vs abyssal", 5, scope_opponent_property=self.abyssal)
        both = self.strike_and_read(self.sweep, self.archer, self.bandit)
        self.assertGreater(both[self.archer.pk], property_only[self.archer.pk])
        self.assertEqual(both[self.bandit.pk], plain[self.bandit.pk])

    def test_no_opponent_scope_reads_no_opponent_facts(self) -> None:
        plain = self.strike_and_read(self.sweep, self.bandit)
        grant_damage_modifier(self.sheet, "Any damage", 2)

        with patch(
            "world.combat.services.techniques.technique_resolver.opponent_facts",
            wraps=opponent_facts,
        ) as read:
            raised = self.strike_and_read(self.sweep, self.bandit)

        read.assert_not_called()
        self.assertGreater(raised[self.bandit.pk], plain[self.bandit.pk])

    def test_an_opponent_scope_reads_each_opponent_once(self) -> None:
        grant_damage_modifier(self.sheet, "Vs abyssal", 5, scope_opponent_property=self.abyssal)
        twin_area = self.technique(
            self.ember, (6, self.fire), (4, self.cold), target_type=ActionTargetType.AREA
        )

        with patch(
            "world.combat.services.techniques.technique_resolver.opponent_facts",
            wraps=opponent_facts,
        ) as read:
            self.strike(twin_area)

        self.assertEqual(read.call_count, 2)
        self.assertGreater(self.lost_health(self.bandit), 0)
