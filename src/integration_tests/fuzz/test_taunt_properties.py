"""Fuzz: what a taunt leaves on its target, as properties (#5328).

The owner's rules, from the issue's spec:

    4. "In a scene, Taunted lands on the taunter's Success or better, and its severity is her
    success level ... A better taunt never leaves a lighter Taunted."

    10. "Taunted lands at once and is never held for an answer."

    The configuration "does nothing when the designation is unset", and staff, not code,
    author the condition.

``apply_taunted`` is the one service every Taunt calls with a severity it has already worked
out from the roll (the scene's success level, the fight's negated one), so these properties
sweep the severity a taunt can arrive with and read what the target holds afterwards. The
journeys in ``integration_tests/test_taunt_journeys.py`` cover the mapping from a roll to a
severity through the real commands.
"""

from __future__ import annotations

from hypothesis import given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import SocialManeuverConfigFactory
from world.combat.services import apply_taunted
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance

# A roll's success level runs a few tiers either side of nothing.
levels = st.integers(-4, 6)
lands = st.integers(1, 6)


def held_severity(target, template) -> int:
    """The severity the database holds for ``template`` on ``target``; 0 when not held."""
    return (
        ConditionInstance.objects.filter(target=target, condition=template)
        .values_list("severity", flat=True)
        .first()
        or 0
    )


class _TauntedDesignated(HypothesisTestCase):
    """Staff have designated Taunted on the configuration."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.taunted = ConditionTemplateFactory(name="Taunted Property")
        SocialManeuverConfigFactory(taunt_success_condition=cls.taunted)

    def fresh_target(self):
        return CharacterSheetFactory().character


class TauntedSeverityProperties(_TauntedDesignated):
    @given(severity=levels)
    def test_only_a_success_level_of_one_or_more_leaves_taunted(self, severity: int) -> None:
        target = self.fresh_target()

        applied = apply_taunted(target, source_character=None, severity=severity)

        self.assertEqual(applied, severity >= 1)
        self.assertEqual(held_severity(target, self.taunted), max(severity, 0))

    @given(first=lands, second=lands)
    def test_a_better_taunt_never_leaves_a_lighter_taunted(self, first: int, second: int) -> None:
        target = self.fresh_target()

        apply_taunted(target, source_character=None, severity=first)
        apply_taunted(target, source_character=None, severity=second)

        self.assertEqual(held_severity(target, self.taunted), max(first, second))

    @given(severity=lands)
    def test_the_same_taunt_twice_leaves_one_condition_at_the_same_severity(
        self, severity: int
    ) -> None:
        target = self.fresh_target()

        apply_taunted(target, source_character=None, severity=severity)
        apply_taunted(target, source_character=None, severity=severity)

        held = ConditionInstance.objects.filter(target=target, condition=self.taunted)
        self.assertEqual(held.count(), 1)
        self.assertEqual(held_severity(target, self.taunted), severity)


class AnUnsetDesignationLeavesNothing(HypothesisTestCase):
    @given(severity=levels)
    def test_with_no_designated_condition_no_taunt_leaves_anything(self, severity: int) -> None:
        SocialManeuverConfigFactory(taunt_success_condition=None)
        target = CharacterSheetFactory().character

        applied = apply_taunted(target, source_character=None, severity=severity)

        self.assertFalse(applied)
        self.assertFalse(ConditionInstance.objects.filter(target=target).exists())
