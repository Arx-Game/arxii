"""Fuzz: what a blow does to health and anima (#5664).

The approved spec's rules: a blow lowers health to 0 first, and only what is left is lethal
damage. The character's anima blocks some of that, and what gets through takes health below 0.
They can never spend more anima than they have. A blow that does not pass 0 rolls nothing.

The share each result blocks and what it costs are staff rows, so the rows are drawn too.
"""

from __future__ import annotations

from unittest.mock import patch

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_every_check_outcome
from world.magic.factories import CharacterAnimaFactory, LethalDamageAnimaAwardFactory
from world.magic.models import CharacterAnima
from world.magic.services import anima_block
from world.traits.factories import CheckOutcomeFactory
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.health import take_damage

healths = st.integers(-60, 120)
amounts = st.integers(0, 200)
animas = st.integers(0, 150)
percents = st.integers(0, 100)
costs = st.integers(0, 30)


class ABlowOnACharacter(HypothesisTestCase):
    @settings(max_examples=80, deadline=None)
    @given(health=healths, amount=amounts, held=animas, percent=percents, per_ten=costs)
    @example(health=6, amount=14, held=15, percent=100, per_ten=5)
    @example(health=40, amount=50, held=2, percent=100, per_ten=5)
    @example(health=14, amount=14, held=50, percent=100, per_ten=5)
    @example(health=-5, amount=10, held=50, percent=100, per_ten=2)
    @example(health=0, amount=10, held=1, percent=100, per_ten=30)
    def test_blocked_and_got_through_add_up_to_what_passed_zero(
        self, health: int, amount: int, held: int, percent: int, per_ten: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        vitals = CharacterVitalsFactory(
            character_sheet=sheet, health=health, max_health=120, base_max_health=120
        )
        CharacterAnimaFactory(character=sheet, current=held, maximum=150)
        success = CheckOutcomeFactory(name="Success", success_level=1)
        LethalDamageAnimaAwardFactory(
            outcome_tier=success, percent_blocked=percent, anima_per_ten_blocked=per_ten
        )
        past = max(0, amount - max(health, 0))
        reports: list[anima_block.AnimaBlock] = []
        real_block = anima_block.block_lethal_damage

        def recording(*args):
            reports.append(real_block(*args))
            return reports[-1]

        with (
            patch.object(anima_block, "block_lethal_damage", recording),
            force_every_check_outcome(success) as capture,
        ):
            taken = take_damage(vitals, amount)

        anima_left = CharacterAnima.objects.get(character=sheet).current
        blocked = past - taken.got_through
        assert taken.dealt == amount
        assert 0 <= blocked <= past
        assert vitals.health == health - (amount - blocked)
        assert 0 <= anima_left <= held
        assert (vitals.health < 0) == (taken.got_through > 0 or health < 0)
        assert len(capture.calls) == (1 if past > 0 and held > 0 else 0)
        spent = sum(report.spent for report in reports)
        assert anima_left == held - spent
        if blocked:
            assert spent > 0 or per_ten == 0
        else:
            # Anima is never taken for nothing.
            assert spent == 0
