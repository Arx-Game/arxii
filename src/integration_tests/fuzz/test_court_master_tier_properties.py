"""Fuzz: a Court master must be strong enough to have servants (#4439).

The rule, from the spec: the induction gulf wants every servant at least one power tier
below the master, and tier 1 (primary class levels 1 to 5) is the lowest tier, so a Court
whose master sits at tier 1 could never swear anyone in. ``Covenant.clean`` refuses such a
master on the ``leader`` field, and no other master.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import CovenantFactory

TIER_ONE_TOP_LEVEL = 5


class CourtMasterTierProperties(HypothesisTestCase):
    @given(level=st.integers(0, 40))
    @example(level=0)
    @example(level=TIER_ONE_TOP_LEVEL)
    @example(level=TIER_ONE_TOP_LEVEL + 1)
    def test_clean_refuses_a_master_exactly_when_she_is_tier_one(self, level: int) -> None:
        master = CharacterSheetFactory()
        if level:
            CharacterClassLevelFactory(
                character=master,
                character_class=CharacterClassFactory(),
                level=level,
                is_primary=True,
            )
            master.invalidate_class_level_cache()
        court = CovenantFactory.build(covenant_type=CovenantType.COURT)
        court.leader = master

        if level <= TIER_ONE_TOP_LEVEL:
            with self.assertRaises(ValidationError) as refused:
                court.clean()
            self.assertEqual(list(refused.exception.message_dict), ["leader"])
        else:
            court.clean()
