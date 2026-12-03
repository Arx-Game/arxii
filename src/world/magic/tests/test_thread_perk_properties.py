"""Properties of the thread perk catalog (#4458).

``ThreadPerk`` is the vow focus pick table renamed and widened. Two rules from the spec:

    "The cost is ``price_for(value, limits)``, so a perk with no limits costs its value."

    "A perk sets at most one of [the seven target foreign keys], and a check constraint
    requires the one it sets to match ``target_kind``."
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.covenants.factories import CovenantRoleFactory
from world.magic.constants import TargetKind
from world.magic.factories import FacetFactory, GiftFactory
from world.magic.models.perks import ThreadPerk
from world.magic.services.perks import perk_cost

values = st.integers(1, 50)


class ThreadPerkCostTests(HypothesisTestCase):
    """A perk with no limits costs its value."""

    @given(value=values)
    @settings(max_examples=25, deadline=None)
    def test_a_perk_with_no_limits_costs_its_value(self, value: int) -> None:
        perk = ThreadPerk.objects.create(
            name=f"Cost perk {value}", value=value, min_thread_level=10
        )
        assert perk_cost(perk) == value


class ThreadPerkTargetTests(HypothesisTestCase):
    """At most one target column is set, and it matches the kind."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.role = CovenantRoleFactory()
        cls.gift = GiftFactory()
        cls.facet = FacetFactory()

    def _targets(self) -> dict[str, tuple[str, object]]:
        return {
            "target_covenant_role": (TargetKind.COVENANT_ROLE, self.role),
            "target_gift": (TargetKind.GIFT, self.gift),
            "target_facet": (TargetKind.FACET, self.facet),
        }

    @given(
        pair=st.sampled_from(
            [
                ("target_covenant_role", "target_gift"),
                ("target_gift", "target_facet"),
                ("target_facet", "target_covenant_role"),
            ]
        ),
        value=values,
    )
    @settings(max_examples=15, deadline=None)
    def test_two_target_columns_are_refused(self, pair: tuple[str, str], value: int) -> None:
        targets = self._targets()
        first, second = pair
        kind = targets[first][0]
        perk = ThreadPerk(
            name=f"Two targets {first} {second} {value}",
            value=value,
            min_thread_level=10,
            target_kind=kind,
            **{first: targets[first][1], second: targets[second][1]},
        )
        with self.assertRaises(ValidationError):
            perk.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            perk.save()

    @given(
        field=st.sampled_from(["target_covenant_role", "target_gift", "target_facet"]),
        value=values,
    )
    @settings(max_examples=15, deadline=None)
    def test_a_target_must_match_the_kind(self, field: str, value: int) -> None:
        targets = self._targets()
        other_kind = next(kind for name, (kind, _) in targets.items() if name != field)
        perk = ThreadPerk(
            name=f"Wrong kind {field} {value}",
            value=value,
            min_thread_level=10,
            target_kind=other_kind,
            **{field: targets[field][1]},
        )
        with self.assertRaises(ValidationError):
            perk.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            perk.save()
