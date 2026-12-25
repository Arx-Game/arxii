"""Fuzz: what a character carries after two conditions meet, as a property (#5854).

The oracle is the issue's own rules for a row on condition A that names B and the result C:

- "When this condition is applied" fires as A arrives on a bearer of B, "When other
  condition is applied" as B arrives on a bearer of A, and "While both are present" as the
  second of the two arrives, whichever it is.
- Remove both leaves neither. Transform replaces A with C. Merge leaves only C.
- Remove this and remove other, under the two "applied" triggers, keep doing what they did:
  they take away only the one that was already there.
- A prevent row keeps the named condition from arriving.

It holds however the two arrive: one call each, or both in one batch.
"""

from __future__ import annotations

from django.test import tag
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.conditions.constants import (
    ConditionInteractionOutcome as Outcome,
    ConditionInteractionTrigger as Trigger,
)
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import (
    ConditionConditionInteraction,
    ConditionInstance,
    ConditionTemplate,
)
from world.conditions.services import apply_condition, bulk_apply_conditions, get_active_conditions
from world.conditions.types import BulkConditionApplication


def _expected(outcome: str, trigger: str, second: str) -> set[str]:
    """What the bearer carries after both arrive, ``second`` being "A" or "B"."""
    first = "B" if second == "A" else "A"
    both = {"A", "B"}
    arrival = Trigger.ON_SELF_APPLIED if second == "A" else Trigger.ON_OTHER_APPLIED
    fires = trigger in {Trigger.WHILE_BOTH_PRESENT, arrival}
    if not fires:
        return both
    if outcome == Outcome.REMOVE_BOTH:
        return set()
    if outcome == Outcome.MERGE:
        return {"C"}
    if outcome == Outcome.TRANSFORM_SELF:
        return {"B", "C"}
    if outcome == Outcome.PREVENT_SELF:
        return {first} if second == "A" else both
    if outcome == Outcome.PREVENT_OTHER:
        return {first} if second == "B" else both
    named = "A" if outcome == Outcome.REMOVE_SELF else "B"
    if named == second and trigger != Trigger.WHILE_BOTH_PRESENT:
        return both
    return both - {named}


@tag("regression")
class TwoConditionsMeetProperties(HypothesisTestCase):
    """Regression for #5854."""

    @settings(max_examples=200, deadline=None)
    @given(
        outcome=st.sampled_from(Outcome.values),
        trigger=st.sampled_from(Trigger.values),
        second=st.sampled_from(("A", "B")),
        together=st.booleans(),
    )
    def test_what_is_left(self, outcome: str, trigger: str, second: str, together: bool) -> None:
        """Regression for #5854."""
        for model in (ConditionInstance, ConditionConditionInteraction, ConditionTemplate):
            model.flush_instance_cache(force=True)
        templates = {key: ConditionTemplateFactory(name=f"Meeting {key}") for key in "ABC"}
        has_result = outcome in (Outcome.MERGE, Outcome.TRANSFORM_SELF)
        ConditionConditionInteractionFactory(
            condition=templates["A"],
            other_condition=templates["B"],
            outcome=outcome,
            trigger=trigger,
            result_condition=templates["C"] if has_result else None,
        )
        target = CharacterFactory()
        order = ("B", "A") if second == "A" else ("A", "B")

        if together:
            results = bulk_apply_conditions(
                [BulkConditionApplication(target=target, template=templates[k]) for k in order]
            )
        else:
            results = [apply_condition(target, templates[k]) for k in order]

        left = {
            key
            for key, template in templates.items()
            if get_active_conditions(target, condition=template).exists()
        }
        self.assertEqual(left, _expected(outcome, trigger, second))
        self.assertEqual(
            {k for k in "ABC" if target.conditions.has_template(templates[k])},
            left,
            "the cached read disagrees with the database",
        )
        # A batch answers for its end; a single call answers for the moment it returned.
        reported = zip(order, results, strict=True) if together else [(order[1], results[1])]
        for key, result in reported:
            self.assertEqual(
                result.instance is not None,
                key in left,
                f"the result for {key} does not say whether it is on the bearer",
            )
