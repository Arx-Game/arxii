"""Fuzz: which technique a passive slot takes (#5848).

The statement, from issue #5848: a passive slot takes a technique exactly when the
technique's ``action_category`` is the slot's.
"""

from __future__ import annotations

from django.test import tag
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.constants import ActionCategory
from world.combat.services import declare_action
from world.combat.test_helpers import make_fight
from world.fatigue.constants import EffortLevel
from world.magic.factories import TechniqueFactory

categories = st.sampled_from(list(ActionCategory.values))


class APassiveSlotTakesOnlyItsOwnCategory(HypothesisTestCase):
    @tag("regression")
    @settings(max_examples=25, deadline=None)
    @given(category=categories, slot=categories)
    @example(category="physical", slot="physical")
    @example(category="physical", slot="social")
    @example(category="physical", slot="mental")
    @example(category="social", slot="physical")
    @example(category="social", slot="social")
    @example(category="social", slot="mental")
    @example(category="mental", slot="physical")
    @example(category="mental", slot="social")
    @example(category="mental", slot="mental")
    def test_taken_exactly_when_the_two_match(self, category: str, slot: str) -> None:
        """Regression for #5848. Every slot took every technique."""
        flush_cache()
        participant = make_fight().participant
        technique = TechniqueFactory(action_category=category)

        try:
            action = declare_action(
                participant, effort_level=EffortLevel.MEDIUM, **{f"{slot}_passive": technique}
            )
        except ValueError:
            taken = False
        else:
            taken = getattr(action, f"{slot}_passive_id") == technique.pk

        assert taken is (category == slot)
