"""Fuzz: which child inherits when a law prefers daughters (#6197).

The rule is the owner's, 2027-01-01: "a son has to be like at least a tier higher", and
between two daughters the higher level wins, then the older. Tiers are five levels each.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from hypothesis import given, strategies as st

from world.societies.houses import services
from world.societies.houses.constants import SuccessionGenderTiebreak, SuccessionOrdering

LAW = SimpleNamespace(
    gender_tiebreak=SuccessionGenderTiebreak.FEMALE,
    ordering_rule=SuccessionOrdering.MOST_POWERFUL_GIFTED,
)
CHILD = st.builds(
    lambda key, level, age: SimpleNamespace(
        sheet=None, gender=SimpleNamespace(key=key), level=level, age=age
    ),
    st.sampled_from(["female", "male"]),
    st.integers(1, 30),
    st.integers(0, 80),
)


def _tier(level: int) -> int:
    return (level - 1) // 5


class DaughtersFirstProperties(SimpleTestCase):
    @given(st.lists(CHILD, min_size=1, max_size=8))
    def test_the_heir_is_the_child_the_rule_names(self, children: list[SimpleNamespace]) -> None:
        with mock.patch.object(services, "_gifted_power_rater", lambda child: child.level):
            heir = min(children, key=services._heir_sort_key(LAW))
        daughters = [c for c in children if c.gender.key == "female"]
        sons = [c for c in children if c.gender.key == "male"]
        if heir.gender.key == "male":
            assert all(_tier(heir.level) > _tier(d.level) for d in daughters)
            rivals = sons
        else:
            assert all(_tier(heir.level) >= _tier(s.level) for s in sons)
            rivals = daughters
        assert all((heir.level, heir.age) >= (r.level, r.age) for r in rivals)
